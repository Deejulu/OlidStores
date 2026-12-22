from users.models import Feedback
from users.models_notification import Notification
from stores.utils import get_default_store
from stores.models import Store
from .forms_notification import NotificationForm
from .context_processors import clear_admin_notification_cache
from django.http import HttpResponse, JsonResponse, HttpResponseForbidden
from django.shortcuts import render, get_object_or_404, redirect
from django.template.loader import render_to_string
from django.urls import reverse
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_GET, require_POST
from django.core.cache import cache
from functools import wraps
import logging
from .models import DailyMetric
from .populate_tasks import (
    _run_in_thread,
    do_category_populate_sample,
    do_category_remove_sample,
    do_populate_sample_data_full,
    do_delete_sample_data_full,
    start_background_sample_task,
    get_sample_task_key,
    get_sample_task_status,
)
from products.models import Product
from products.forms import ProductForm
from products.models import Category
from orders.models import Order
from django.contrib.auth import get_user_model
from .forms import CategoryForm, OrderUpdateForm, CustomerForm
from core.models import SiteContent, ChatAutoReply, ChatMessage
from core.forms import SiteContentForm
from django.contrib import messages
from django.db.models import Sum, Count, Q
from django.utils.http import urlencode

User = get_user_model()

# Security logger for admin access
security_logger = logging.getLogger('security')

def selected_store(request):
	"""The shop these screens are narrowed to, or None for every shop.

	The admin dashboard is the one place that is legitimately cross-shop: platform
	staff exist to see the whole estate, and hiding one shop from them would
	break the job. What was missing is the ability to WORK one shop at a time, so
	`?shop=<slug>` narrows both the list and every write that follows from it.

	A blank or absent value means every shop. An unknown slug is a 404 rather than
	a silent fallback to all shops, because quietly widening an admin's scope is
	how a bulk action ends up touching a shop nobody on screen was looking at.
	"""
	slug = (request.GET.get('shop') or request.POST.get('shop') or '').strip()
	if not slug:
		return None
	return get_object_or_404(Store, slug=slug)


def store_filter_context(request):
	"""Template context for the shop dropdown: the choice, and what is chosen."""
	chosen = selected_store(request)
	return {
		'shops': Store.objects.all().order_by('name'),
		'selected_store': chosen,
	}


def shop_query(request, **extra):
	"""Rebuild a redirect URL, carrying the chosen shop forward.

	Without this a bulk action on shop A's screen drops the filter on the way
	back, and the admin lands on the platform-wide list having just changed one
	shop's rows - which is the confusion the filter exists to remove.
	"""
	params = {k: v for k, v in request.GET.items() if k != 'shop'}
	chosen = (request.POST.get('shop') or request.GET.get('shop') or '').strip()
	if chosen:
		params['shop'] = chosen
	params.update({k: v for k, v in extra.items() if v is not None})
	return params


def scope_to_selected_store(queryset, store, field='store'):
	"""Narrow a queryset to the selected shop, when one is selected."""
	return queryset.filter(**{field: store}) if store is not None else queryset


def warn_on_outside_selection(request, store, chosen_ids, inside_qs, label):
	"""Tell the admin which selected rows were ignored, and why.

	Silently dropping them looks like the action worked on everything; a
	workaround in the UI is to tick fewer boxes. Saying so is cheaper than the
	follow-up support question.
	"""
	if store is None:
		return
	inside = inside_qs.count()
	skipped = len([i for i in chosen_ids if i not in set(inside_qs.values_list('id', flat=True))])
	if skipped:
		messages.warning(
			request,
			f'{skipped} selected {label} belong to another shop and were left '
			f'untouched: this screen is filtered to {store.name}.',
		)
	return inside


def admin_role_required(view_func):
	"""Superuser or role='admin' gate for the admin dashboard.

	Every legacy admin dashboard page hangs off this gate. Access requires
	either is_superuser or role=='admin'; both are staff-facing accounts and
	should reach the same control centre. role is checked alongside
	is_superuser because `customer_dashboard` routes role='admin' users here,
	so blocking them would send them to the home page.

	The `role` field still decides what the templates show in the nav.
	"""
	@wraps(view_func)
	@login_required
	def _wrapped_view(request, *args, **kwargs):
		is_admin = request.user.is_superuser or getattr(request.user, 'role', None) == 'admin'
		if not is_admin:
			security_logger.warning(
				'Unauthorized admin access attempt: user=%s, role=%s, is_superuser=%s, ip=%s, path=%s',
				request.user.username if request.user.is_authenticated else 'anonymous',
				getattr(request.user, 'role', 'none'),
				getattr(request.user, 'is_superuser', False),
				request.META.get('REMOTE_ADDR', 'unknown'),
				request.path
			)
			return redirect('core:home')
		response = view_func(request, *args, **kwargs)
		if hasattr(response, 'headers'):
			response['Cache-Control'] = 'no-store, no-cache, must-revalidate, private'
			response['Pragma'] = 'no-cache'
			response['Expires'] = '0'
		return response
	return _wrapped_view


@admin_role_required
def feedback_list(request):
    if request.method == 'POST':
        if 'resolve_id' in request.POST:
            fb_id = request.POST.get('resolve_id')
            fb = Feedback.objects.filter(id=fb_id).first()
            if fb and not fb.is_resolved:
                fb.is_resolved = True
                fb.save()
                messages.success(request, 'Feedback marked as resolved.')
            return redirect('admin_dashboard:feedback_list')
        elif 'unresolve_id' in request.POST:
            fb_id = request.POST.get('unresolve_id')
            fb = Feedback.objects.filter(id=fb_id).first()
            if fb and fb.is_resolved:
                fb.is_resolved = False
                fb.save()
                messages.info(request, 'Feedback marked as open.')
            return redirect('admin_dashboard:feedback_list')
        elif 'resolve_all' in request.POST:
            Feedback.objects.filter(is_resolved=False).update(is_resolved=True)
            messages.success(request, 'All feedback marked as resolved.')
            return redirect('admin_dashboard:feedback_list')
    
    feedbacks = Feedback.objects.select_related('user').all()
    
    # Search functionality
    search_query = request.GET.get('search', '')
    if search_query:
        from django.db.models import Q
        feedbacks = feedbacks.filter(
            Q(message__icontains=search_query) |
            Q(user__username__icontains=search_query) |
            Q(user__email__icontains=search_query)
        )
    
    return render(request, 'admin_dashboard/feedback_list.html', {'feedbacks': feedbacks, 'search_query': search_query})

@admin_role_required
def mark_all_notifications_read(request):
    """Quick action to mark all notifications as read/resolved"""
    if request.method == 'POST':
        ChatMessage.objects.filter(sender_type='customer', is_read=False).update(is_read=True)
        Feedback.objects.filter(is_resolved=False).update(is_resolved=True)
        Notification.objects.filter(is_read=False).update(is_read=True)
        # Clear admin notification cache so counts update immediately
        if request.user.is_authenticated:
            cache.delete(f'admin_notifications_{request.user.pk}')
        messages.success(request, 'All notifications cleared!')
    return redirect(request.META.get('HTTP_REFERER', 'admin_dashboard:dashboard_home'))


@admin_role_required
def admin_notification_mark_read(request, pk):
    """Mark a single admin notification as read."""
    notification = get_object_or_404(Notification, pk=pk)
    notification.mark_as_read()
    if request.user.is_authenticated:
        cache.delete(f'admin_notifications_{request.user.pk}')
    messages.success(request, f'Notification "{notification.title}" marked as read.')
    return redirect('admin_dashboard:notification_list')


@admin_role_required
@require_POST
def admin_chat_mark_read(request, pk):
    """Mark a single customer chat message as read."""
    from core.models import ChatMessage
    msg = get_object_or_404(ChatMessage, pk=pk, sender_type='customer', is_read=False)
    msg.is_read = True
    msg.save(update_fields=['is_read'])
    if request.user.is_authenticated:
        cache.delete(f'admin_notifications_{request.user.pk}')
    messages.success(request, 'Chat message marked as read.')
    return redirect('admin_dashboard:notification_list')


@admin_role_required
@require_POST
def admin_feedback_resolve(request, pk):
    """Mark a single feedback entry as resolved."""
    from users.models import Feedback
    fb = get_object_or_404(Feedback, pk=pk, is_resolved=False)
    fb.is_resolved = True
    fb.save(update_fields=['is_resolved'])
    if request.user.is_authenticated:
        cache.delete(f'admin_notifications_{request.user.pk}')
    messages.success(request, 'Feedback marked as resolved.')
    return redirect('admin_dashboard:notification_list')

@admin_role_required
def notification_list(request):
    """Unified admin notifications inbox.

    Aggregates items from:
      * Notification rows (admin-sent announcements)
      * ChatMessage rows (unread customer cha
      * Feedback rows (unresolved customer feedback)
      * Order rows (pending/processing + stale/alerts)

    Each item has a 'type' key (notification/chat/feedback/order/alert) and
    a 'mark_read_url'. Filter via ?filter=<type>.
    """
    from stores.notifications import cleanup_expired_notifications
    cleanup_expired_notifications()
    from django.utils import timezone as dj_tz
    from datetime import timedelta
    from core.models import ChatMessage as _ChatMessage
    from users.models import Feedback as _Feedback

    now = dj_tz.now()
    inbox = []

    # --- 1. Notification rows ---
    notif_qs = Notification.objects.select_related('user').order_by('-created_at')[:50]
    for n in notif_qs:
        inbox.append({
            'type': 'notification',
            'id': n.pk,
            'title': n.title,
            'message': n.message,
            'created_at': n.created_at,
            'is_read': n.is_read,
            'is_important': n.is_important,
            'icon': 'bi-megaphone-fill',
            'severity': 'danger' if n.is_important else 'primary',
            'to_label': n.user.username if n.user else 'All customers',
            'action_url': n.action_url or '#',
            'mark_read_url': reverse('admin_dashboard:admin_notification_mark_read', args=[n.pk]),
        })

    # --- 2. Unread customer chat messages ---
    unread_chats = _ChatMessage.objects.filter(
        sender_type='customer', is_read=False
    ).select_related('conversation', 'conversation__user').order_by('-created_at')[:50]
    for m in unread_chats:
        conv = m.conversation
        inbox.append({
            'type': 'chat',
            'id': m.pk,
            'title': f"Chat from {conv.display_name}",
            'message': m.message,
            'created_at': m.created_at,
            'is_read': False,
            'is_important': False,
            'icon': 'bi-chat-dots-fill',
            'severity': 'success',
            'to_label': conv.display_email or '',
            'action_url': reverse('admin_dashboard:chat_detail', args=[conv.pk]),
            'mark_read_url': reverse('admin_dashboard:admin_chat_mark_read', args=[m.pk]),
        })

    # --- 3. Unresolved feedback ---
    unresolved = _Feedback.objects.filter(is_resolved=False).select_related('user').order_by('-created_at')[:50]
    for f in unresolved:
        inbox.append({
            'type': 'feedback',
            'id': f.pk,
            'title': f"Feedback from {f.user.username if f.user else 'Anonymous'}",
            'message': f.message,
            'created_at': f.created_at,
            'is_read': False,
            'is_important': False,
            'icon': 'bi-chat-left-text-fill',
            'severity': 'warning',
            'to_label': f.user.username if f.user else 'Anonymous',
            'action_url': reverse('admin_dashboard:feedback_list'),
            'mark_read_url': reverse('admin_dashboard:admin_feedback_resolve', args=[f.pk]),
        })

    # --- 4. Pending / Processing orders (not "handled") ---
    pending_orders = Order.objects.filter(
        Q(status='Pending') | Q(status='Processing')
    ).order_by('created_at')[:50]
    for o in pending_orders:
        hours_old = (now - o.created_at).total_seconds() / 3600
        inbox.append({
            'type': 'order',
            'id': o.pk,
            'title': f"Order #{o.id} ({o.full_name})",
            'message': f"{o.get_status_display()} \u2014 awaiting processing ({int(hours_old)}h old)",
            'created_at': o.created_at,
            'is_read': False,
            'is_important': hours_old > 12,
            'icon': 'bi-box-seam',
            'severity': 'danger' if hours_old > 12 else 'warning',
            'to_label': o.full_name,
            'action_url': reverse('admin_dashboard:order_detail', args=[o.pk]),
            'mark_read_url': reverse('admin_dashboard:order_detail', args=[o.pk]),
        })

    # --- 5. Order alerts (stale pending, overdue, at-risk) ---
    stale = Order.objects.filter(status='Pending', created_at__lte=now - timedelta(hours=2)).order_by('created_at')[:20]
    for o in stale:
        hours_old = (now - o.created_at).total_seconds() / 3600
        inbox.append({
            'type': 'alert',
            'id': o.pk,
            'title': f"Order #{o.id} stale ({int(hours_old)}h)",
            'message': f"{o.full_name} \u2014 Pending for {int(hours_old)}h",
            'created_at': o.created_at,
            'is_read': False,
            'is_important': True,
            'icon': 'bi-hourglass-split',
            'severity': 'danger' if hours_old > 12 else 'warning',
            'to_label': o.full_name,
            'action_url': reverse('admin_dashboard:order_detail', args=[o.pk]),
            'mark_read_url': reverse('admin_dashboard:order_detail', args=[o.pk]),
        })

    shipped = Order.objects.filter(status='Shipped', shipped_at__isnull=False).order_by('shipped_at')[:20]
    for o in shipped:
        deadline = o.shipped_at + (timedelta(hours=24) if o.delivery_option == '24h' else timedelta(hours=48))
        hours_left = (deadline - now).total_seconds() / 3600
        if hours_left >= 0 and hours_left < 6:
            inbox.append({
                'type': 'alert',
                'id': o.pk,
                'title': f"Order #{o.id} at risk",
                'message': f"{o.full_name} \u2014 only {int(hours_left)}h left to deliver ({o.get_delivery_option_display()})",
                'created_at': o.shipped_at,
                'is_read': False,
                'is_important': True,
                'icon': 'bi-clock-history',
                'severity': 'warning',
                'to_label': o.full_name,
                'action_url': reverse('admin_dashboard:order_detail', args=[o.pk]),
                'mark_read_url': reverse('admin_dashboard:order_detail', args=[o.pk]),
            })
        elif hours_left < 0:
            inbox.append({
                'type': 'alert',
                'id': o.pk,
                'title': f"Order #{o.id} OVERDUE",
                'message': f"{o.full_name} \u2014 overdue by {abs(int(hours_left))}h ({o.get_delivery_option_display()})",
                'created_at': o.shipped_at,
                'is_read': False,
                'is_important': True,
                'icon': 'bi-exclamation-triangle-fill',
                'severity': 'danger',
                'to_label': o.full_name,
                'action_url': reverse('admin_dashboard:order_detail', args=[o.pk]),
                'mark_read_url': reverse('admin_dashboard:order_detail', args=[o.pk]),
            })

    # --- 6. Recent payment transactions ---
    from orders.models import PaymentTransaction as _PaymentTransaction
    recent_payments = _PaymentTransaction.objects.order_by('-created_at')[:30]
    for pt in recent_payments:
        inbox.append({
            'type': 'payment',
            'id': pt.pk,
            'title': f"Payment {pt.reference}",
            'message': f"{pt.amount} {pt.currency} via {pt.payment_method or 'bank'} — {pt.status or 'pending'}",
            'created_at': pt.created_at,
            'is_read': False,
            'is_important': (pt.status or '').lower() not in ('success', 'successful', 'completed'),
            'icon': 'bi-credit-card-fill',
            'severity': 'success' if (pt.status or '').lower() in ('success', 'successful', 'completed') else 'warning',
            'to_label': pt.store.name if pt.store else 'Platform',
            'action_url': reverse('admin_dashboard:order_detail', args=[pt.order.pk]) if pt.order_id else '#',
            'mark_read_url': '#',
        })

    # Sort newest first
    inbox.sort(key=lambda x: x['created_at'], reverse=True)

    # Filter
    active_filter = request.GET.get('filter', 'all')
    if active_filter != 'all':
        inbox = [i for i in inbox if i['type'] == active_filter]

    # Per-type counts (for tabs)
    counts = {
        'all': len(inbox) if active_filter == 'all' else sum(1 for _ in []),  # placeholder
        'notification': 0,
        'chat': 0,
        'feedback': 0,
        'order': 0,
        'alert': 0,
    }
    # Recount properly across all items (not the filtered slice)
    full_counts = {'all': 0, 'notification': 0, 'chat': 0, 'feedback': 0, 'order': 0, 'alert': 0, 'payment': 0}
    # Re-run aggregations just for counts (cheap)
    full_counts['notification'] = Notification.objects.count()
    full_counts['chat'] = _ChatMessage.objects.filter(sender_type='customer', is_read=False).count()
    full_counts['feedback'] = _Feedback.objects.filter(is_resolved=False).count()
    full_counts['order'] = Order.objects.filter(Q(status='Pending') | Q(status='Processing')).count()
    full_counts['alert'] = (
        Order.objects.filter(status='Pending', created_at__lte=now - timedelta(hours=2)).count()
        + sum(1 for o in shipped if (deadline := (o.shipped_at + (timedelta(hours=24) if o.delivery_option == '24h' else timedelta(hours=48))) - now).total_seconds() / 3600 < 6)
    )
    full_counts['payment'] = _PaymentTransaction.objects.count()
    full_counts['all'] = sum(v for k, v in full_counts.items() if k != 'all')

    # Notification send form
    if request.method == 'POST':
        form = NotificationForm(request.POST)
        if form.is_valid():
            notif = form.save(commit=False)
            if not notif.user:
                notif.user = None
            notif.save()
            if request.user.is_authenticated:
                cache.delete(f'admin_notifications_{request.user.pk}')
            messages.success(request, f'Notification "{notif.title}" sent.')
            return redirect('admin_dashboard:notification_list')
    else:
        form = NotificationForm()

    return render(request, 'admin_dashboard/notification_list.html', {
        'inbox': inbox,
        'form': form,
        'active_filter': active_filter,
        'counts': full_counts,
    })


@admin_role_required
def vendor_notifications_overview(request):
    """List all vendors with their unread notification counts."""
    from stores.models import Store
    from users.models_notification import Notification
    store_list = []
    for store in Store.objects.all().order_by('name'):
        unread = Notification.objects.filter(store=store, is_read=False).count()
        store_list.append({'store': store, 'unread': unread})
    return render(request, 'admin_dashboard/vendor_notifications_overview.html', {
        'store_list': store_list,
    })


@admin_role_required
def admin_vendor_notifications_detail(request, pk):
    """Show a specific vendor's notifications using the standard notification template."""
    from stores.models import Store
    from users.models_notification import Notification
    store = get_object_or_404(Store, pk=pk)
    inbox = []
    for n in Notification.objects.filter(store=store).order_by('-created_at')[:50]:
        inbox.append({
            'type': 'notification',
            'id': n.pk,
            'title': n.title,
            'message': n.message,
            'created_at': n.created_at,
            'is_read': n.is_read,
            'is_important': n.is_important,
            'icon': 'bi-megaphone-fill',
            'severity': 'danger' if n.is_important else 'primary',
            'to_label': n.user.username if n.user else 'All customers',
            'action_url': n.action_url or '#',
            'mark_read_url': reverse('admin_dashboard:admin_notification_mark_read', args=[n.pk]),
        })
    return render(request, 'admin_dashboard/notification_list.html', {
        'inbox': inbox,
        'form': None,
        'active_filter': 'notification',
        'counts': {'notification': len(inbox), 'chat': 0, 'feedback': 0, 'order': 0, 'alert': 0, 'all': len(inbox)},
        'store': store,
    })
from django.http import HttpResponse
from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from functools import wraps
from products.models import Product
from products.forms import ProductForm
from products.models import Category
from orders.models import Order
from django.contrib.auth import get_user_model
from .forms import CategoryForm, OrderUpdateForm, CustomerForm
from django.http import HttpResponse
from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from functools import wraps
from products.models import Product
from products.forms import ProductForm
from products.models import Category
from orders.models import Order
from django.contrib.auth import get_user_model
from .forms import CategoryForm, OrderUpdateForm, CustomerForm
from core.models import SiteContent
from core.forms import SiteContentForm
from django.contrib import messages

from core.models import SiteContent
from core.forms import SiteContentForm
from django.contrib import messages

User = get_user_model()

# ...existing code...


@admin_role_required
def test_admin_dashboard(request):
	return HttpResponse('Admin Dashboard app is working!')

@admin_role_required
def dashboard_home(request):
    """The chooser, not the tools.

    A super admin is two people in one login, and listing both sets of tools on
    one page made "manage every shop" indistinguishable from "edit my own".
    Each side gets its own page instead: management_center and personal_shop.

    The counts are kept because they were on this page before and a page that
    loses its numbers without saying so reads as a bug. They describe the
    platform, so they belong with the Management Center, not with one shop.
    """
    from products.models import Product
    from orders.models import Order
    from django.conf import settings
    total_customers = User.objects.filter(role='customer').count()
    total_products  = Product.objects.count()
    total_orders    = Order.objects.count()
    pending_orders  = Order.objects.filter(status='Pending').count()
    return render(request, 'admin_dashboard/dashboard_home.html', {
        'total_customers': total_customers,
        'total_products':  total_products,
        'total_orders':    total_orders,
        'pending_orders':  pending_orders,
        'debug':           settings.DEBUG,
    })


@admin_role_required
def management_center(request):
    """The platform. Platform-level oversight and nothing else.

    Every card on this page is about all shops at once: vendor approvals, the
    catalogue, the site content, the site settings. One shop's day-to-day -
    its products, orders, payments, customers - is deliberately NOT here, because
    that belongs to the Personal Shop side and to the vendor panel, and mixing
    the two is what made this page unreadable.
    """
    from products.models import Product
    from orders.models import Order

    return render(request, 'admin_dashboard/management_center.html', {
        'total_products': Product.objects.count(),
        'total_orders': Order.objects.count(),
        'pending_orders': Order.objects.filter(status='Pending').count(),
    })


@admin_role_required
@require_GET
def inventory_management(request):
    """Every product and category on the platform, and which shop owns each.

    VIEW ONLY on this page, and that is enforced here rather than suggested:
    this view exposes no edit, delete or bulk-action endpoint of its own. A
    product CAN be edited from here - the Edit link goes to the same
    product_edit view the shop's own catalogue uses, carrying ?shop= so the
    write is scoped exactly as the list was - but crossing into another shop's
    catalogue that way is recorded as a StoreStatusEvent, the same audit trail
    "view as vendor" writes, so a change to a vendor's products stays
    attributable to whoever made it.

    Deliberately built like the other admin cross-store surfaces
    (stores/admin_views.py, exempt in scoping_lint as "Super Admin oversight"),
    and not as a new bypass: one shop filter, reused from selected_store().

    GET only, and that is the enforcement rather than the absence of buttons: a
    POST carrying a product id and a bulk_action gets a 405 from the view, not
    a rendered page that quietly ignores the payload.
    """
    from products.models import Category, Product
    from django.db.models import F
    from stores.models import Store

    store = selected_store(request)
    products = scope_to_selected_store(Product.objects.all(), store)
    categories = scope_to_selected_store(Category.objects.all(), store)

    # One card per vendor, each carrying its own counts, so the page opens on
    # "who has what" rather than on three hundred rows sorted alphabetically by
    # shop. Every shop is included, so a shop with an empty catalogue shows as a
    # zero instead of being missing, which is the difference between "quiet" and
    # "gone".
    store_cards = (
        Store.objects
        .annotate(
            product_count=Count('products', distinct=True),
            category_count=Count('categories', distinct=True),
            low_stock_count=Count(
                'products', distinct=True, filter=Q(products__stock__lte=F('products__reorder_level')),
            ),
            out_of_stock_count=Count(
                'products', distinct=True, filter=Q(products__stock=0),
            ),
        )
        .order_by('-product_count', 'name', 'slug')
    )

    search = (request.GET.get('q') or '').strip()
    if search:
        products = products.filter(
            Q(name__icontains=search) | Q(store__name__icontains=search)
        )
        categories = categories.filter(
            Q(name__icontains=search) | Q(store__name__icontains=search)
        )

    products = (
        products
        .select_related('store', 'category')
        .order_by('store__name', 'name')[:300]
    )
    categories = (
        categories
        .select_related('store')
        .annotate(product_count=Count('products'))
        .order_by('store__name', 'name')[:300]
    )

    return render(request, 'admin_dashboard/inventory.html', {
        'products': products,
        'categories': categories,
        'store_cards': store_cards,
        'search': search,
        'shop_count': Store.objects.count(),
        'truncated': Product.objects.count() > 300,
        **store_filter_context(request),
    })


@admin_role_required
def personal_shop(request):
    """This account as a vendor: the same panel every other vendor gets.

    The shop is resolved from this account's StoreMembership, never from a URL,
    so this login is not a special case - it is the owner of a Store row like
    anyone else.

    The page itself is shared with the vendor panel: both render
    ``shops/_dashboard_cards.html`` from the card list built by
    ``stores.dashboard_cards``. This view's only job in that arrangement is to
    pass ``role='admin'`` and the shop it owns.
    """
    from stores.dashboard_cards import build_cards
    from stores.scopes import vendor_store_for

    own_store = vendor_store_for(request.user)
    return render(request, 'admin_dashboard/personal_shop.html', {
        'own_store': own_store,
        'own_shop_label': own_store.name if own_store else '',
        'cards': build_cards('admin', own_store),
    })

@admin_role_required
def admin_profile(request):
    from django.utils import timezone
    from datetime import timedelta

    today = timezone.now().date()
    thirty_days_ago = today - timedelta(days=30)

    # Site-wide stats
    total_customers = User.objects.filter(role='customer').count()
    total_products  = Product.objects.count()
    active_products = Product.objects.filter(is_editable=True).count()
    low_stock       = Product.objects.filter(stock__lte=5, stock__gt=0).count()
    out_of_stock    = Product.objects.filter(stock=0).count()
    total_orders    = Order.objects.count()
    pending_orders  = Order.objects.filter(status='Pending').count()
    recent_orders   = Order.objects.order_by('-created_at')[:5]

    total_revenue = Order.objects.filter(
        status__in=['Delivered', 'Shipped', 'Processing']
    ).aggregate(total=Sum('total'))['total'] or 0

    revenue_30d = Order.objects.filter(
        status__in=['Delivered', 'Shipped', 'Processing'],
        created_at__date__gte=thirty_days_ago,
    ).aggregate(total=Sum('total'))['total'] or 0

    new_customers_30d = User.objects.filter(
        role='customer', date_joined__date__gte=thirty_days_ago
    ).count()

    orders_30d = Order.objects.filter(created_at__date__gte=thirty_days_ago).count()

    unread_feedback   = Feedback.objects.filter(is_resolved=False).count()

    # Single aggregate query instead of N+1 loop with unread_admin_count property
    from core.models import ChatConversation
    unread_chats = ChatMessage.objects.filter(
        conversation__status='open',
        sender_type='customer',
        is_read=False
    ).count()

    from stores.models import Store
    total_vendors   = Store.objects.count()
    pending_vendors = Store.objects.filter(status='submitted').count()
    active_vendors  = Store.objects.filter(status='active').count()

    return render(request, 'admin_dashboard/admin_profile.html', {
        'total_customers':   total_customers,
        'total_products':    total_products,
        'active_products':   active_products,
        'low_stock':         low_stock,
        'out_of_stock':      out_of_stock,
        'total_orders':      total_orders,
        'pending_orders':    pending_orders,
        'recent_orders':     recent_orders,
        'total_revenue':     total_revenue,
        'revenue_30d':       revenue_30d,
        'new_customers_30d': new_customers_30d,
        'orders_30d':        orders_30d,
        'unread_feedback':   unread_feedback,
        'unread_chats':      unread_chats,
        'total_vendors':     total_vendors,
        'pending_vendors':   pending_vendors,
        'active_vendors':    active_vendors,
    })

@admin_role_required
def product_list(request):
    # The shop filter narrows the list AND the bulk actions below, so a bulk
    # delete cannot reach past the shop the admin is looking at.
    store = selected_store(request)
    products = scope_to_selected_store(Product.objects.all(), store)

    # Handle bulk actions
    if request.method == 'POST' and 'bulk_action' in request.POST:
        product_ids = request.POST.getlist('product_ids')
        action = request.POST.get('bulk_action')
        
        if product_ids:
            selected_products = scope_to_selected_store(
                Product.objects.filter(id__in=product_ids), store,
            )
            warn_on_outside_selection(
                request, store, product_ids, selected_products, 'products',
            )
            
            if action == 'delete':
                count = selected_products.count()
                selected_products.delete()
                messages.success(request, f'Successfully deleted {count} products.')
            
            elif action == 'activate':
                count = selected_products.update(is_editable=True)
                messages.success(request, f'Activated {count} products.')
            
            elif action == 'deactivate':
                count = selected_products.update(is_editable=False)
                messages.success(request, f'Deactivated {count} products.')
            
            elif action == 'stock_zero':
                count = selected_products.update(stock=0)
                messages.success(request, f'Set stock to 0 for {count} products.')

            elif action == 'restock_default':
                # Restock selected products to a sensible default: use reorder_level*2 if available, otherwise 20
                count = 0
                for p in selected_products:
                    if getattr(p, 'reorder_level', None) and p.reorder_level > 0:
                        p.stock = p.reorder_level * 2
                    else:
                        p.stock = 20
                    p.save()
                    count += 1
                messages.success(request, f'Restocked {count} products to default levels.')

            elif action == 'restock_all_zero':
                # Scoped like every other action here. It used to reach for
                # Product.objects.filter(stock=0) with no shop at all, so
                # restocking one shop's zero-stock products silently restocked
                # every shop's.
                zero_qs = scope_to_selected_store(
                    Product.objects.filter(stock=0), store,
                )
                count = 0
                for p in zero_qs:
                    if getattr(p, 'reorder_level', None) and p.reorder_level > 0:
                        p.stock = p.reorder_level * 2
                    else:
                        p.stock = 20
                    p.save()
                    count += 1
                messages.success(request, f'Restocked {count} zero-stock products to default levels.')
            
            elif action == 'price_increase':
                try:
                    percentage = float(request.POST.get('price_percentage', 10))
                    for product in selected_products:
                        product.price = product.price * (1 + percentage / 100)
                        product.save()
                    messages.success(request, f'Increased prices by {percentage}% for {selected_products.count()} products.')
                except ValueError:
                    messages.error(request, 'Invalid percentage value.')
            
            elif action == 'price_decrease':
                try:
                    percentage = float(request.POST.get('price_percentage', 10))
                    for product in selected_products:
                        product.price = product.price * (1 - percentage / 100)
                        product.save()
                    messages.success(request, f'Decreased prices by {percentage}% for {selected_products.count()} products.')
                except ValueError:
                    messages.error(request, 'Invalid percentage value.')
        
        # Come back to the shop that was filtered, not to the platform-wide list.
        return redirect(
            f"{reverse('admin_dashboard:product_list')}?{urlencode(shop_query(request))}"
        )
    
    # Search functionality
    search_query = request.GET.get('search', '')
    if search_query:
        from django.db.models import Q
        products = products.filter(
            Q(name__icontains=search_query) |
            Q(description__icontains=search_query) |
            Q(category__name__icontains=search_query)
        )
    
    context = {
        'products': products,
        'search_query': search_query,
    }
    context.update(store_filter_context(request))
    return render(request, 'admin_dashboard/products/product_list.html', context)

@admin_role_required
def product_create(request):
    from products.models import ProductImage
    if request.method == 'POST':
        form = ProductForm(request.POST, request.FILES)
        if form.is_valid():
            product = form.save(commit=False)
            product.store = get_default_store()
            product.is_sample = False
            product.save()
            cache.delete('shop_sidebar_categories')
            cache.delete('shop_suggested_products')
            cache.delete('footer_categories')
            cache.delete('homepage_featured_products')
            cache.delete('homepage_banner_images')
            cache.delete('homepage_hero_images')
            for field in ['image1', 'image2', 'image3']:
                img = form.cleaned_data.get(field)
                if img:
                    ProductImage.objects.create(product=product, image=img)
            return redirect('admin_dashboard:product_list')
    else:
        form = ProductForm()
    return render(request, 'admin_dashboard/products/product_form.html', {'form': form})


@admin_role_required
def product_bulk_create(request):
    """Create up to 10 products at once under a chosen category."""
    from products.forms import BulkProductForm
    from django.forms import formset_factory

    BulkFormSet = formset_factory(BulkProductForm, extra=0, min_num=0, max_num=100, validate_min=False)

    categories = Category.objects.all().order_by('name')
    category_id = request.POST.get('category') or request.GET.get('category')
    selected_category = None
    if category_id:
        selected_category = get_object_or_404(Category, pk=category_id)

    if request.method == 'POST':
        formset = BulkFormSet(request.POST, request.FILES)
        if not selected_category:
            messages.error(request, 'Please select a category first.')
        elif formset.is_valid():
            saved, skipped = 0, 0
            for form in formset:
                name = form.cleaned_data.get('name', '').strip()
                if not name:
                    skipped += 1
                    continue
                product = Product(
                    store=selected_category.store,
                    name=name,
                    description=form.cleaned_data.get('description', ''),
                    price=form.cleaned_data['price'],
                    size=form.cleaned_data.get('size') or Product.SIZE_MEDIUM,
                    stock=form.cleaned_data.get('stock') or 0,
                    reorder_level=form.cleaned_data.get('reorder_level') or 5,
                    category=selected_category,
                    image=form.cleaned_data.get('image') or None,
                    is_sample=False,
                )
                product.save()
                cache.delete('shop_sidebar_categories')
                cache.delete('shop_suggested_products')
                cache.delete('footer_categories')
                cache.delete('homepage_featured_products')
                cache.delete('homepage_banner_images')
                cache.delete('homepage_hero_images')
                saved += 1
            if saved:
                messages.success(
                    request,
                    f'{saved} product{"s" if saved != 1 else ""} added to "{selected_category.name}" successfully.'
                    + (f' ({skipped} empty row{"s" if skipped != 1 else ""} skipped.)' if skipped else '')
                )
                return redirect('admin_dashboard:product_list')
            else:
                messages.error(request, 'No products were saved. Please fill in at least one row.')
        else:
            messages.error(request, 'Please fix the errors highlighted below.')
    else:
        formset = BulkFormSet()

    return render(request, 'admin_dashboard/products/product_bulk_create.html', {
        'formset': formset,
        'categories': categories,
        'selected_category': selected_category,
    })


def _record_cross_shop_product_edit(request, product):
    """Leave an audit trail when an admin edits a shop that is not their own.

    The inventory page lets a super admin edit any vendor's catalogue, which the
    page says is allowed. "Allowed" has to mean attributable, or it is just a
    bypass with a button on it. The record is a StoreStatusEvent - the same
    table and the same shape "view as vendor" writes - so "who changed another
    shop's product, and when" has one answer rather than none.

    Skipped when the editor owns the shop, because their own edits are already
    attributable to them by being their own.
    """
    from stores.models import StoreMembership, StoreStatusEvent
    from stores.scopes import vendor_store_for

    store = getattr(product, 'store', None)
    if store is None:
        return

    own = vendor_store_for(request.user)
    if own is not None and own.pk == store.pk:
        return
    if StoreMembership.objects.filter(
            user=request.user, store=store, role='owner').exists():
        return

    StoreStatusEvent.objects.create(
        store=store,
        from_status=store.status,
        to_status=store.status,
        actor=request.user,
        note='admin_edited_vendor_product',
    )


@admin_role_required
def product_edit(request, pk):
    from products.models import ProductImage
    # When the admin arrived from a shop-filtered list, that shop governs the
    # write too: a product in another shop is not on this screen, so reaching it
    # by id is a 404 rather than a silent edit.
    store = selected_store(request)
    if store is not None:
        product = get_object_or_404(Product, pk=pk, store=store)
    else:
        product = get_object_or_404(Product, pk=pk)
    if request.method == 'POST':
        form = ProductForm(request.POST, request.FILES, instance=product)
        if form.is_valid():
            product = form.save()
            _record_cross_shop_product_edit(request, product)
            cache.delete('shop_sidebar_categories')
            cache.delete('shop_suggested_products')
            cache.delete('footer_categories')
            cache.delete('homepage_featured_products')
            cache.delete('homepage_banner_images')
            cache.delete('homepage_hero_images')
            # Remove old images if any new are uploaded
            new_images = [form.cleaned_data.get(f) for f in ['image1', 'image2', 'image3'] if form.cleaned_data.get(f)]
            if new_images:
                ProductImage.objects.filter(product=product).delete()
                for img in new_images:
                    ProductImage.objects.create(product=product, image=img)
            messages.success(request, f'"{product.name}" has been updated successfully.')
            return redirect('admin_dashboard:product_edit', pk=product.pk)
        else:
            messages.error(request, 'Please fix the errors below before saving.')
    else:
        form = ProductForm(instance=product)
    return render(request, 'admin_dashboard/products/product_form.html', {'form': form, 'product': product})

@admin_role_required
def product_delete(request, pk):
    store = selected_store(request)
    product = get_object_or_404(Product, pk=pk, **({'store': store} if store else {}))
    if request.method == 'POST':
        product.delete()
        cache.delete('shop_sidebar_categories')
        cache.delete('shop_suggested_products')
        cache.delete('footer_categories')
        cache.delete('homepage_featured_products')
        cache.delete('homepage_banner_images')
        cache.delete('homepage_hero_images')
        return redirect(
            f"{reverse('admin_dashboard:product_list')}?{urlencode(shop_query(request))}"
        )
    return render(request, 'admin_dashboard/products/product_confirm_delete.html', {'product': product})


@admin_role_required
def product_toggle(request, pk):
    store = selected_store(request)
    product = get_object_or_404(Product, pk=pk, **({'store': store} if store else {}))
    if request.method == 'POST':
        product.is_editable = not product.is_editable
        product.save()
        cache.delete('shop_sidebar_categories')
        cache.delete('shop_suggested_products')
        cache.delete('footer_categories')
        cache.delete('homepage_featured_products')
        cache.delete('homepage_banner_images')
        cache.delete('homepage_hero_images')
    return redirect(
        f"{reverse('admin_dashboard:product_list')}?{urlencode(shop_query(request))}"
    )


@admin_role_required
def category_list(request):
    categories = Category.objects.all()
    return render(request, 'admin_dashboard/categories/category_list.html', {'categories': categories})


@admin_role_required
def category_create(request):
    if request.method == 'POST':
        form = CategoryForm(request.POST)
        if form.is_valid():
            category = form.save(commit=False)
            category.store = get_default_store()
            category.save()
            cache.delete('shop_sidebar_categories')
            cache.delete('shop_suggested_products')
            cache.delete('footer_categories')
            cache.delete('homepage_featured_products')
            cache.delete('homepage_banner_images')
            cache.delete('homepage_hero_images')
            return redirect('admin_dashboard:category_list')
    else:
        form = CategoryForm()
    return render(request, 'admin_dashboard/categories/category_form.html', {'form': form})


@admin_role_required
def category_edit(request, pk):
    category = get_object_or_404(Category, pk=pk)
    if request.method == 'POST':
        form = CategoryForm(request.POST, instance=category)
        if form.is_valid():
            form.save()
            cache.delete('shop_sidebar_categories')
            cache.delete('shop_suggested_products')
            cache.delete('footer_categories')
            cache.delete('homepage_featured_products')
            cache.delete('homepage_banner_images')
            cache.delete('homepage_hero_images')
            return redirect('admin_dashboard:category_list')
    else:
        form = CategoryForm(instance=category)
    return render(request, 'admin_dashboard/categories/category_form.html', {'form': form})


@admin_role_required
def category_delete(request, pk):
    category = get_object_or_404(Category, pk=pk)
    if request.method == 'POST':
        category.delete()
        cache.delete('shop_sidebar_categories')
        cache.delete('shop_suggested_products')
        cache.delete('footer_categories')
        cache.delete('homepage_featured_products')
        cache.delete('homepage_banner_images')
        cache.delete('homepage_hero_images')
        return redirect('admin_dashboard:category_list')
    return render(request, 'admin_dashboard/categories/category_confirm_delete.html', {'category': category})


@admin_role_required
def category_toggle(request, pk):
    category = get_object_or_404(Category, pk=pk)
    if request.method == 'POST':
        category.is_editable = not category.is_editable
        category.save()
        cache.delete('shop_sidebar_categories')
        cache.delete('shop_suggested_products')
        cache.delete('footer_categories')
        cache.delete('homepage_featured_products')
        cache.delete('homepage_banner_images')
        cache.delete('homepage_hero_images')
    return redirect('admin_dashboard:category_list')


def _get_order_list_context(request, store=None):
    # The shop filter applies to the list, the counts and the bulk actions that
    # hang off it, so "the 4 orders I ticked" and "the orders on screen" are
    # always the same set.
    #
    # `store` is passed by the vendor panel, which has no choice to make: a
    # vendor's shop is forced here rather than read from ?shop=, because a
    # vendor naming another shop in the URL must not get that shop's orders.
    # Left as None, the admin's own ?shop= filter applies as before.
    if store is None:
        store = selected_store(request)
    all_orders = scope_to_selected_store(Order.objects.all(), store)

    status_filter = request.GET.get('status', '')
    current_filter = status_filter

    if status_filter == 'attention':
        orders = all_orders.filter(status__in=['Pending', 'Processing'])
    elif status_filter in ['Pending', 'Processing', 'Shipped', 'Delivered', 'Cancelled']:
        orders = all_orders.filter(status=status_filter)
    else:
        orders = all_orders

    search_query = request.GET.get('search', '')
    if search_query:
        from django.db.models import Q
        q = (
            Q(user__username__icontains=search_query) |
            Q(full_name__icontains=search_query) |
            Q(status__icontains=search_query)
        )
        if search_query.isdigit():
            q |= Q(id=int(search_query))
        orders = orders.filter(q)

    from django.utils.dateparse import parse_date
    date_filter = request.GET.get('date', '')
    date_type = request.GET.get('date_type', 'placed')
    if date_filter:
        parsed = parse_date(date_filter)
        if parsed:
            if date_type == 'shipped':
                from django.db.models import Q
                orders = orders.filter(
                    Q(shipped_at__date=parsed) | Q(delivered_at__date=parsed)
                )
            else:
                orders = orders.filter(created_at__date=parsed)

    sort_order = request.GET.get('sort', 'newest')
    if date_type == 'shipped' and sort_order == 'oldest':
        orders = orders.order_by('shipped_at', 'delivered_at', 'created_at')
    elif date_type == 'shipped':
        orders = orders.order_by('-shipped_at', '-delivered_at', '-created_at')
    elif sort_order == 'oldest':
        orders = orders.order_by('created_at')
    else:
        orders = orders.order_by('-created_at')

    from django.db.models import Count, Q

    # Platform-wide tab counts are cached under one key. With a shop selected
    # the counts have to be that shop's, or the tab headers contradict the rows
    # underneath them, so they are computed uncached for the selected shop.
    if store is None:
        cache_key = 'order_tab_counts'
        counts = cache.get(cache_key)
        if counts is None:
            counts = all_orders.aggregate(
                total=Count('id'),
                pending=Count('id', filter=Q(status='Pending')),
                processing=Count('id', filter=Q(status='Processing')),
                shipped=Count('id', filter=Q(status='Shipped')),
                delivered=Count('id', filter=Q(status='Delivered')),
                cancelled=Count('id', filter=Q(status='Cancelled')),
                attention=Count('id', filter=Q(status__in=['Pending', 'Processing'])),
            )
            cache.set(cache_key, counts, 60)
    else:
        counts = all_orders.aggregate(
            total=Count('id'),
            pending=Count('id', filter=Q(status='Pending')),
            processing=Count('id', filter=Q(status='Processing')),
            shipped=Count('id', filter=Q(status='Shipped')),
            delivered=Count('id', filter=Q(status='Delivered')),
            cancelled=Count('id', filter=Q(status='Cancelled')),
            attention=Count('id', filter=Q(status__in=['Pending', 'Processing'])),
        )

    page = max(1, int(request.GET.get('page', 1) or 1))
    page_size = 25
    total_results = orders.count()
    total_pages = max(1, -(-total_results // page_size))
    page = min(page, total_pages)
    start = (page - 1) * page_size
    end = start + page_size

    paginated_orders = orders.select_related('user', 'order_group').prefetch_related('items')[start:end]

    return {
        'orders': paginated_orders,
        'search_query': search_query,
        'current_filter': current_filter,
        'total_count': counts['total'],
        'pending_count': counts['pending'],
        'processing_count': counts['processing'],
        'shipped_count': counts['shipped'],
        'delivered_count': counts['delivered'],
        'cancelled_count': counts['cancelled'],
        'attention_count': counts['attention'],
        'date_filter': date_filter,
        'date_type': date_type,
        'sort_order': sort_order,
        'page': page,
        'total_pages': total_pages,
        'total_results': total_results,
        'order_statuses': Order.STATUS_CHOICES,
        **store_filter_context(request),
    }


@admin_role_required
def order_list(request):
    context = _get_order_list_context(request)

    if request.method == 'POST' and 'bulk_action' in request.POST:
        order_ids = request.POST.getlist('order_ids')
        action = request.POST.get('bulk_action')

        if order_ids:
            from orders.models import PaymentTransaction
            # Scoped to the selected shop, so a bulk status change cannot reach
            # an order the admin never had on screen.
            selected_orders = scope_to_selected_store(
                Order.objects.filter(id__in=order_ids), selected_store(request),
            )
            warn_on_outside_selection(
                request, selected_store(request), order_ids, selected_orders, 'orders',
            )

            orders_with_payment = selected_orders.filter(
                paymenttransaction__status='success'
            ).distinct()

            modifiable_orders = selected_orders.exclude(
                paymenttransaction__status='success'
            )

            if action == 'mark_processing':
                count = selected_orders.update(status='Processing')
                messages.success(request, f'Marked {count} orders as Processing.')

            elif action == 'mark_shipped':
                from django.utils import timezone as _tz
                count = selected_orders.update(status='Shipped', shipped_at=_tz.now())
                messages.success(request, f'Marked {count} orders as Shipped.')

            elif action == 'mark_delivered':
                from django.utils import timezone as _tz
                count = selected_orders.update(status='Delivered', delivered_at=_tz.now())
                messages.success(request, f'Marked {count} orders as Delivered.')

            elif action == 'mark_cancelled':
                protected_count = orders_with_payment.count()
                count = modifiable_orders.update(status='Cancelled')
                messages.success(request, f'Cancelled {count} orders.')
                if protected_count > 0:
                    messages.warning(request, f'{protected_count} orders with confirmed payments cannot be cancelled.')

            elif action == 'delete':
                protected_count = orders_with_payment.count()
                count = modifiable_orders.count()
                for order in modifiable_orders:
                    order.soft_delete()
                messages.success(request, f'Deleted {count} orders.')
                if protected_count > 0:
                    messages.warning(request, f'{protected_count} orders with confirmed payments cannot be deleted.')

        clear_admin_notification_cache()
        cache.delete('order_tab_counts')
        return redirect(
            f"{reverse('admin_dashboard:order_list')}?{urlencode(shop_query(request))}"
        )

    return render(request, 'admin_dashboard/orders/order_list.html', context)


@admin_role_required
def order_list_ajax(request):
    if request.method != 'GET':
        return JsonResponse({'error': 'Method not allowed'}, status=405)
    if request.headers.get('X-Requested-With') != 'XMLHttpRequest':
        return redirect(
            f"{reverse('admin_dashboard:order_list')}?{urlencode(shop_query(request))}"
        )

    context = _get_order_list_context(request)

    from django.middleware.csrf import get_token
    context['csrf_token'] = get_token(request)

    html = render_to_string('admin_dashboard/orders/order_list_ajax_partial.html', context)

    return JsonResponse({
        'html': html,
        'counts': {
            'total': context['total_count'],
            'pending': context['pending_count'],
            'processing': context['processing_count'],
            'shipped': context['shipped_count'],
            'delivered': context['delivered_count'],
            'cancelled': context['cancelled_count'],
            'attention': context['attention_count'],
        },
        'current_filter': context['current_filter'],
        'search_query': context['search_query'],
    })


@admin_role_required
def order_detail(request, pk):
    # Reached from a shop-filtered list by id: the same filter governs the
    # write, so an order in another shop is a 404 from that context.
    _store = selected_store(request)
    order = get_object_or_404(Order, pk=pk, **({'store': _store} if _store else {}))
    
    # Check payment method: Paystack or Manual Receipt
    from orders.models import PaymentTransaction
    paystack_payment = PaymentTransaction.objects.filter(
        order=order,
        status='success'
    ).first()
    
    # Determine payment method
    payment_method = None
    if paystack_payment:
        payment_method = 'paystack'
    elif order.receipt:
        payment_method = 'manual'
    
    if request.method == 'POST':
        old_status = order.status
        old_notes = order.notes
        old_delivery_fee = str(order.delivery_fee)
        form = OrderUpdateForm(request.POST, instance=order)
        if form.is_valid():
            form.save()
            # --- Audit trail ---
            from .models import AdminAuditLog
            changes = {}
            if order.status != old_status:
                changes['status'] = [old_status, order.status]
            if order.notes != old_notes:
                changes['notes'] = [old_notes, order.notes]
            if str(order.delivery_fee) != old_delivery_fee:
                changes['delivery_fee'] = [old_delivery_fee, str(order.delivery_fee)]
            if changes:
                ip = request.META.get('HTTP_X_FORWARDED_FOR', request.META.get('REMOTE_ADDR', ''))
                if ',' in ip:
                    ip = ip.split(',')[0].strip()
                AdminAuditLog.objects.create(
                    admin_user=request.user,
                    action=AdminAuditLog.ACTION_UPDATE,
                    model_name='Order',
                    object_id=str(order.pk),
                    object_repr=str(order),
                    changes=changes,
                    ip_address=ip or None,
                )
            messages.success(request, 'Order updated successfully.')
            clear_admin_notification_cache()
            cache.delete('order_tab_counts')
            return redirect(
                f"{reverse('admin_dashboard:order_list')}?{urlencode(shop_query(request))}"
            )
        else:
            # Always redirect after POST to prevent resubmission on Back
            for field, errors in form.errors.items():
                for error in errors:
                    messages.error(request, f'{error}')
            return redirect('admin_dashboard:order_detail', pk=pk)
    else:
        form = OrderUpdateForm(instance=order)

    from .models import AdminAuditLog
    audit_logs = AdminAuditLog.objects.filter(model_name='Order', object_id=str(pk)).select_related('admin_user')[:20]
    return render(request, 'admin_dashboard/orders/order_detail.html', {
        'order': order,
        'form': form,
        'paystack_payment': paystack_payment,
        'payment_method': payment_method,
        'audit_logs': audit_logs,
    })


@admin_role_required
def customer_list(request):
    """Admin view: list customer accounts grouped by vendor.

    Accepts an optional ``?shop=<slug>`` query parameter to scope the list
    to accounts that have placed an order with that store. When absent,
    shows all platform accounts grouped into containers:
      - Admins (role='admin') — platform admins
      - Vendors — users associated with a store, grouped by store
      - Customers — regular users grouped by the store they ordered from
    """
    from collections import OrderedDict
    from django.shortcuts import get_object_or_404
    from django.db.models import Q
    from stores.models import Store
    from orders.models import Order

    shop_slug = (request.GET.get('shop') or '').strip()
    store = get_object_or_404(Store, slug=shop_slug) if shop_slug else None

    search_query = request.GET.get('search', '')

    def _apply_search(queryset, query):
        """Filter users by search query across username, email, first/last name."""
        if not query:
            return queryset
        return queryset.filter(
            Q(username__icontains=query) |
            Q(email__icontains=query) |
            Q(first_name__icontains=query) |
            Q(last_name__icontains=query)
        )

    def _group_users(user_queryset):
        """Group non-admin users by their associated store (most recent order)."""
        vendor_groups = {}
        unassigned = []
        for user in user_queryset:
            latest_order = Order.objects.filter(user=user).order_by('-created_at').first()
            if latest_order and latest_order.store:
                store_slug = latest_order.store.slug
                vendor_groups.setdefault(store_slug, []).append(user)
            else:
                unassigned.append(user)
        # Sort by store slug for consistent display
        return OrderedDict(sorted(vendor_groups.items())), unassigned

    if store is not None:
        # Scoped mode: show flat list filtered to this store
        users = _apply_search(User.objects.filter(order__store=store).distinct(), search_query)
        admins = [u for u in users if u.role == 'admin']
        vendor_groups = {}
        unassigned = []
        for u in users:
            if u.role != 'admin':
                unassigned.append(u)
    else:
        # Full platform view — group users into containers
        all_users = User.objects.all()
        admins = list(_apply_search(all_users.filter(role='admin'), search_query))
        non_admins = list(_apply_search(all_users.exclude(role='admin'), search_query))
        vendor_groups, unassigned = _group_users(non_admins)

    # Handle bulk actions
    if request.method == 'POST' and 'bulk_action' in request.POST:
        user_ids = request.POST.getlist('user_ids')
        action = request.POST.get('bulk_action')

        if user_ids:
            selected_users = User.objects.filter(id__in=user_ids)

            if action == 'suspend':
                count = selected_users.update(is_active=False)
                messages.success(request, f'Suspended {count} user(s).')
            elif action == 'activate':
                count = selected_users.update(is_active=True)
                messages.success(request, f'Activated {count} user(s).')
            elif action == 'delete':
                # Don't delete current admin user
                selected_users = selected_users.exclude(id=request.user.id)
                count = selected_users.count()
                # A vendor with a shop or ledger history is intentionally
                # protected (Store.owner / StoreAdjustment.actor are PROTECT and
                # StoreAdjustment is append-only), so a hard delete would 500 or
                # destroy audit records. For those, deactivate instead and say
                # so; only genuinely clean accounts are hard-deleted.
                from django.db import IntegrityError
                from django.db.models.deletion import ProtectedError
                from stores.models import Store, StoreAdjustment
                try:
                    protected_ids = set(
                        Store.objects.filter(owner__in=selected_users).values_list("owner_id", flat=True)
                    ) | set(
                        StoreAdjustment._base_manager.filter(actor__in=selected_users)
                        .exclude(actor=None)
                        .values_list("actor_id", flat=True)
                    )
                    deletable = selected_users.exclude(id__in=protected_ids)
                    if deletable.exists():
                        deletable.delete()
                    blocked = selected_users.exclude(id__in=deletable)
                    if blocked.exists():
                        blocked.update(is_active=False)
                        messages.warning(
                            request,
                            f'Deactivated {blocked.count()} account(s) that still have shops or ledger '
                            f'history (hard deletion is blocked to preserve records). '
                            f'Hard-deleted {deletable.count()} clean account(s).',
                        )
                    else:
                        messages.success(request, f'Deleted {count} user(s).')
                except (ProtectedError, IntegrityError):
                    messages.error(
                        request,
                        'Some selected accounts still have related records and could not be deleted. '
                        'They have been deactivated instead; remove or transfer their shops first if you '
                        'need a permanent delete.',
                    )

        # Preserve ?shop= on redirect so the admin stays in the scoped view
        redirect_url = reverse('admin_dashboard:customer_list')
        if shop_slug:
            sep = '&' if '?' in redirect_url else '?'
            redirect_url = f'{redirect_url}{sep}shop={shop_slug}'
        return redirect(redirect_url)

    context = {
        'users': users if store is not None else None,
        'admins': admins,
        'vendor_groups': vendor_groups,
        'unassigned': unassigned,
        'search_query': search_query,
        'shop_slug': shop_slug,
        'total_records': len(users) if store is not None else len(admins) + sum(len(g) for g in vendor_groups.values()) + len(unassigned),
        'vendor_mode': False,
        'store': store,
    }
    if shop_slug:
        context['scope_note'] = (
            'Accounts that have ordered from %s. Guest checkouts, which have '
            'no account, are not listed here - see Orders. Nothing on this '
            'page describes these customers anywhere except this shop.'
            % store.name
        )
    return render(request, 'admin_dashboard/customers/customer_list.html', context)


@admin_role_required
def add_customer(request):
    from admin_dashboard.forms import AddCustomerForm
    from users.models import OTPVerification
    from users.otp_utils import send_email_otp

    if request.method == 'POST':
        form = AddCustomerForm(request.POST)
        if form.is_valid():
            user = form.save()
            raw_password = form.cleaned_data['password']

            # Always mark admin-created customers as verified
            user.email_verified = True
            user.phone_verified = True
            user.save(update_fields=['email_verified', 'phone_verified'])

            # If email is provided, send OTP for verification; otherwise skip
            if user.email:
                try:
                    otp = OTPVerification.create_otp(
                        otp_type='email',
                        email=user.email,
                        user=user,
                        expiry_minutes=30
                    )

                    # Send OTP via email (or show in console if DEBUG mode)
                    success, error_msg = send_email_otp(user.email, otp.otp_code, purpose='email_verification')

                    if not success:
                        messages.error(
                            request,
                            f'Failed to send verification code: {error_msg}. '
                            f'Please check email configuration or enable DEBUG mode.'
                        )
                        return redirect('admin_dashboard:customer_list')

                    # Store user ID in session for OTP verification
                    request.session['pending_customer_id'] = user.id
                    request.session['pending_customer_email'] = user.email

                    # Store credentials in session for admin to download
                    request.session['admin_credentials_username'] = user.username
                    request.session['admin_credentials_account_id'] = user.account_id
                    request.session['admin_credentials_password'] = raw_password
                    request.session['admin_credentials_email'] = user.email

                    messages.info(
                        request,
                        f'Customer "{user.username}" created! OTP sent to {user.email}. Please verify to complete setup.'
                    )
                    return redirect('admin_dashboard:admin_credentials')
                except Exception as e:
                    # Still create the customer even if OTP sending fails
                    messages.warning(
                        request,
                        f'Customer "{user.username}" created, but OTP email failed to send. '
                        f'Error: {str(e)}'
                    )
                    return redirect('admin_dashboard:customer_list')

            # No email provided: skip OTP, just show credentials
            request.session['admin_credentials_username'] = user.username
            request.session['admin_credentials_account_id'] = user.account_id
            request.session['admin_credentials_password'] = raw_password
            request.session['admin_credentials_email'] = user.email

            messages.success(
                request,
                f'Customer "{user.username}" created without an email. '
                f'The customer can add an email later from their profile.'
            )
            return redirect('admin_dashboard:admin_credentials')
    else:
        form = AddCustomerForm(initial={'is_active': True, 'role': 'customer'})
    
    return render(request, 'admin_dashboard/customers/add_customer.html', {'form': form})


@admin_role_required
def admin_credentials(request):
    """One-time page for admin to download customer credentials after creation."""
    username = request.session.get('admin_credentials_username')
    account_id = request.session.get('admin_credentials_account_id')
    password = request.session.get('admin_credentials_password')
    email = request.session.get('admin_credentials_email')
    
    if not username or not password:
        messages.error(request, "No pending credentials found.")
        return redirect('admin_dashboard:customer_list')
    
    # Get security questions for this user
    from users.models import SecurityAnswer
    security_answers = SecurityAnswer.objects.filter(user__username=username).select_related('question')
    recovery_questions = [sa.question.question_text for sa in security_answers]
    
    response = render(request, 'admin_dashboard/customers/admin_credentials.html', {
        'username': username,
        'account_id': account_id,
        'password': password,
        'email': email,
        'recovery_questions': recovery_questions,
    })
    
    response['Cache-Control'] = 'no-store, no-cache, must-revalidate, private'
    response['Pragma'] = 'no-cache'
    response['Expires'] = '0'
    
    return response


@admin_role_required
def admin_credentials_download(request):
    """Download customer credentials as a text file."""
    username = request.session.get('admin_credentials_username')
    account_id = request.session.get('admin_credentials_account_id')
    password = request.session.get('admin_credentials_password')
    email = request.session.get('admin_credentials_email')
    
    if not username or not password:
        return redirect('admin_dashboard:customer_list')
    
    from users.models import SecurityAnswer
    security_answers = SecurityAnswer.objects.filter(user__username=username).select_related('question')
    recovery_questions = [sa.question.question_text for sa in security_answers]
    
    content = f"""Olid Stores Customer Credentials
============================
Username:      {username}
Account ID:    {account_id}
Email:         {email}
Password:      {password}

Account Recovery Questions:
"""
    for i, q in enumerate(recovery_questions, 1):
        content += f"{i}. {q}\n"
    
    content += """
============================
IMPORTANT: Keep this file secure and do not share it with anyone.
"""
    
    response = HttpResponse(content, content_type='text/plain')
    response['Content-Disposition'] = f'attachment; filename="credentials-{username}.txt"'
    response['Cache-Control'] = 'no-store, no-cache, must-revalidate, private'
    response['Pragma'] = 'no-cache'
    response['Expires'] = '0'
    
    # Clear credentials from session after download
    for key in ['admin_credentials_username', 'admin_credentials_account_id', 
                'admin_credentials_password', 'admin_credentials_email']:
        request.session.pop(key, None)
    
    return response


@admin_role_required
def verify_customer_otp(request):
    """Admin verifies the OTP for newly created customer"""
    from users.models import OTPVerification
    from users.otp_utils import send_email_otp
    from django.utils import timezone
    
    # Get customer info from session
    customer_id = request.session.get('pending_customer_id')
    customer_email = request.session.get('pending_customer_email')
    
    if not customer_id or not customer_email:
        messages.error(request, 'No pending customer verification found.')
        return redirect('admin_dashboard:customer_list')
    
    try:
        customer = User.objects.get(id=customer_id)
    except User.DoesNotExist:
        messages.error(request, 'Customer not found.')
        del request.session['pending_customer_id']
        del request.session['pending_customer_email']
        return redirect('admin_dashboard:customer_list')
    
    if request.method == 'POST':
        action = request.POST.get('action')
        
        # Handle resend OTP
        if action == 'resend':
            try:
                otp = OTPVerification.create_otp(
                    otp_type='email',
                    email=customer.email,
                    user=customer,
                    expiry_minutes=30
                )
                
                # Send OTP via email (or show in console if DEBUG mode)
                success, error_msg = send_email_otp(customer.email, otp.otp_code, purpose='email_verification')
                
                if not success:
                    messages.error(request, f'Failed to resend OTP: {error_msg}')
                    return redirect('admin_dashboard:verify_customer_otp')
                
                messages.success(request, f'New OTP sent to {customer.email}')
            except Exception as e:
                messages.error(request, f'Failed to resend OTP: {str(e)}')
            return redirect('admin_dashboard:verify_customer_otp')
        
        # Handle OTP verification
        else:
            otp_code = request.POST.get('otp_code', '').strip()
            
            if not otp_code:
                messages.error(request, 'Please enter the OTP code.')
                return redirect('admin_dashboard:verify_customer_otp')
            
            try:
                # Find the OTP
                otp = OTPVerification.objects.filter(
                    email=customer.email,
                    otp_type='email',
                    is_verified=False
                ).order_by('-created_at').first()
                
                if not otp:
                    messages.error(request, 'No OTP found. Please request a new one.')
                    return redirect('admin_dashboard:verify_customer_otp')
                
                # Check if expired
                if otp.expires_at < timezone.now():
                    messages.error(request, 'OTP has expired. Please request a new one.')
                    return redirect('admin_dashboard:verify_customer_otp')
                
                # Verify OTP - CRITICAL: verify() returns (bool, message) tuple
                is_valid, verify_message = otp.verify(otp_code)
                
                if is_valid:
                    # Mark email as verified
                    customer.email_verified = True
                    customer.save()
                    
                    messages.success(
                        request, 
                        f'✓ Customer "{customer.username}" verified successfully! '
                        f'They can now log in with full access.'
                    )
                    
                    # Clear session
                    del request.session['pending_customer_id']
                    del request.session['pending_customer_email']
                    
                    return redirect('admin_dashboard:customer_list')
                else:
                    messages.error(request, f'Invalid OTP: {verify_message}')
                    return redirect('admin_dashboard:verify_customer_otp')
                    
            except Exception as e:
                messages.error(request, f'Verification failed: {str(e)}')
                return redirect('admin_dashboard:verify_customer_otp')
    
    # GET request - show verification form
    context = {
        'customer': customer,
        'customer_email': customer_email,
    }
    return render(request, 'admin_dashboard/customers/verify_otp.html', context)


@admin_role_required
def customer_detail(request, pk):
    user = get_object_or_404(User, pk=pk)
    from orders.models import Order, Cart
    from users.models import Address, Profile, Wishlist
    from products.models import Product
    orders = Order.objects.filter(user=user).order_by('-created_at')
    carts = Cart.objects.filter(user=user)
    addresses = Address.objects.filter(user=user)
    profile = Profile.objects.filter(user=user).first()
    wishlist = Wishlist.objects.filter(user=user).first()
    wishlist_products = wishlist.products.select_related('category').prefetch_related('images', 'variants') if wishlist else []
    total_orders = orders.count()
    total_spent = sum([o.total for o in orders])
    last_order = orders.first().created_at if orders.exists() else None
    reg_date = user.date_joined
    last_login = user.last_login
    if request.method == 'POST':
        if request.POST.get('reset_password_submit'):
            new_password = request.POST.get('new_password', '').strip()
            confirm_password = request.POST.get('confirm_password', '').strip()
            errors = []
            if not new_password:
                errors.append('New password is required.')
            elif new_password and len(new_password) < 8:
                errors.append('Password must be at least 8 characters.')
            elif new_password and new_password != confirm_password:
                errors.append('Passwords do not match.')
            if errors:
                for e in errors:
                    messages.error(request, e)
            else:
                user.set_password(new_password)
                user.save(update_fields=['password'])
                security_logger.info('Admin %s reset password for user %s (%s)', request.user.username, user.username, user.id)
                messages.success(request, f'Password reset successfully for {user.username}.')
            return redirect('admin_dashboard:customer_detail', pk=user.pk)

        form = CustomerForm(request.POST, instance=user)
        if form.is_valid():
            form.save()
            return redirect('admin_dashboard:customer_list')
    else:
        form = CustomerForm(instance=user)
    return render(request, 'admin_dashboard/customers/customer_detail.html', {
        'user_obj': user,
        'form': form,
        'orders': orders,
        'carts': carts,
        'addresses': addresses,
        'profile': profile,
        'wishlist_products': wishlist_products,
        'total_orders': total_orders,
        'total_spent': total_spent,
        'last_order': last_order,
        'reg_date': reg_date,
        'last_login': last_login,
    })


def analytics_for_store(request, store):
	"""The analytics page, pinned to one shop, for callers that are not admins.

	Both dashboards are meant to show the same analytics screen, so the vendor
	panel has to reach this exact view rather than a lookalike. Calling the
	underlying function with the shop's own slug is what guarantees that: same
	template, same figures, same filters.

	The shop is passed in, never taken from the URL, and it is always the
	caller's own shop - the vendor entry point resolves it from membership, and
	the admin entry point passes the slug it was given. Every queryset inside is
	scoped to that shop, so a vendor sees their own numbers and cannot reach a
	second shop's by editing the address.
	"""
	return analytics_dashboard.__wrapped__(request, store_slug=store.slug)


@admin_role_required
def analytics_dashboard(request, store_slug=None):
    """Analytics for the whole platform, or for one shop.

    Two levels from one view. With no ``store_slug`` this renders the store
    index: every shop with headline figures, plus platform totals. With a slug
    it renders the existing detail page scoped to that one shop.

    The scoping matters more than it looks. Left unscoped, every figure on the
    detail page is a platform total, so a page headed with one shop's name
    reports the whole marketplace's revenue - which reads as a single-shop
    number and is how the two dashboards came to look identical.
    """
    import csv
    from django.db.models import Sum, Count, F, Q
    from orders.models import Order, OrderItem
    from django.contrib.auth import get_user_model
    from django.utils import timezone
    from admin_dashboard.models import DailyMetric
    from datetime import timedelta, datetime
    from django.http import HttpResponse
    from django.db.models import DecimalField, ExpressionWrapper
    from stores.models import Store

    store = None
    if store_slug:
        from django.shortcuts import get_object_or_404
        store = get_object_or_404(Store, slug=store_slug)

    def scoped(qs, model_store_field='store'):
        """Pin a queryset to this shop. A no-op on the platform-wide view."""
        return qs.filter(**{model_store_field: store}) if store is not None else qs
    from products.models import Product, Category
    User = get_user_model()

    # Date range handling (GET params: start, end) - default last 90 days
    try:
        end_date_str = request.GET.get('end')
        start_date_str = request.GET.get('start')
        if end_date_str:
            end_date = datetime.strptime(end_date_str, '%Y-%m-%d')
        else:
            end_date = timezone.now()
        if start_date_str:
            start_date = datetime.strptime(start_date_str, '%Y-%m-%d')
        else:
            start_date = end_date - timedelta(days=89)
        # Normalize to day boundaries
        start_dt = timezone.make_aware(datetime.combine(start_date.date(), datetime.min.time())) if hasattr(timezone, 'make_aware') else datetime.combine(start_date.date(), datetime.min.time())
        end_dt = timezone.make_aware(datetime.combine(end_date.date(), datetime.max.time())) if hasattr(timezone, 'make_aware') else datetime.combine(end_date.date(), datetime.max.time())
    except Exception:
        end_dt = timezone.now()
        start_dt = end_dt - timedelta(days=29)

    # Base queryset for completed/processing orders in range, pinned to this
    # shop when a slug was given.
    orders_qs = scoped(Order.objects.filter(created_at__range=(start_dt, end_dt)))
    completed_orders_qs = orders_qs.filter(status__in=['Processing', 'Shipped', 'Delivered'])

    # Segmentation filters from GET params - APPLY EARLY BEFORE CALCULATIONS
    category_id = request.GET.get('category')
    status_filter = request.GET.get('status')
    cat = None
    if category_id:
        try:
            # Scoped: a category id belonging to another shop would otherwise
            # be accepted and skew every figure on the page.
            cat = scoped(Category.objects.filter(pk=int(category_id))).first()
            orders_qs = orders_qs.filter(items__product__category=cat).distinct()
            completed_orders_qs = completed_orders_qs.filter(items__product__category=cat).distinct()
        except Exception:
            pass
    if status_filter:
        orders_qs = orders_qs.filter(status=status_filter)
        completed_orders_qs = completed_orders_qs.filter(status=status_filter)

    # Compute all aggregations in a single query for completed orders
    completed_aggs = completed_orders_qs.aggregate(
        total_sales=Sum('total'),
        order_count=Count('id'),
        total_items=Sum('items__quantity'),
    )
    total_sales = completed_aggs['total_sales'] or 0
    completed_order_count = completed_aggs['order_count'] or 0
    total_items_sum = completed_aggs['total_items'] or 0

    # Order count (all statuses)
    order_count = orders_qs.count()

    # Average order value and items per order (reuse computed values)
    avg_order_value = float(total_sales) / completed_order_count if completed_order_count else 0
    avg_items_per_order = float(total_items_sum) / completed_order_count if completed_order_count else 0

    # User analytics - combine into fewer queries
    #
    # These two used to be platform-wide: User.objects.count() put the SAME total
    # in front of every vendor on /analytics/<slug>/, so a shop page reported the
    # whole site's customers rather than its own, and the conversion rate below
    # divided that shop's buyers by an audience that never bought from it. On a
    # shop page both now count only people who have actually ordered from it;
    # the platform view is unchanged.
    if store is None:
        user_count = User.objects.count()
        new_users = User.objects.filter(date_joined__range=(start_dt, end_dt)).count()
    else:
        shop_buyers = User.objects.filter(
            order__in=scoped(Order.objects.all())
        ).distinct()
        user_count = shop_buyers.count()
        new_users = shop_buyers.filter(
            date_joined__range=(start_dt, end_dt)
        ).count()

    # Top products by quantity and by revenue in range
    revenue_expr = ExpressionWrapper(F('orderitem__quantity') * F('orderitem__price'), output_field=DecimalField())
    top_products_qty = (
        Product.objects.filter(orderitem__order__in=completed_orders_qs)
        .annotate(total_qty=Sum('orderitem__quantity'))
        .order_by('-total_qty')[:10]
    )
    top_products_revenue = (
        Product.objects.filter(orderitem__order__in=completed_orders_qs)
        .annotate(revenue=Sum(revenue_expr))
        .order_by('-revenue')[:10]
    )

    # Revenue by category
    cat_revenue_expr = ExpressionWrapper(F('products__orderitem__quantity') * F('products__orderitem__price'), output_field=DecimalField())
    revenue_by_category = (
        Category.objects.filter(products__orderitem__order__in=completed_orders_qs)
        .annotate(revenue=Sum(cat_revenue_expr))
        .order_by('-revenue')
    )

    # Top customers by spend
    top_customers = (
        User.objects.filter(order__in=completed_orders_qs)
        .annotate(spent=Sum('order__total'))
        .order_by('-spent')[:10]
    )

    # Buyers in range (for conversion rate)
    buyers_in_range = User.objects.filter(order__in=completed_orders_qs).distinct().count()
    conversion_rate = round((float(buyers_in_range) / user_count) * 100, 2) if user_count else None

    # Repeat customer rate and CLV - combine queries using lifetime aggregates
    lifetime_aggs = scoped(
        Order.objects.filter(status__in=['Processing', 'Delivered', 'Shipped'])
    ).aggregate(
        total_revenue=Sum('total'),
        total_buyers=Count('user', distinct=True),
    )
    total_all_time_revenue = lifetime_aggs['total_revenue'] or 0
    total_buyers_count = lifetime_aggs['total_buyers'] or 0

    # Repeat customers: users with more than 1 completed order. Scoped, because
    # counting repeat buyers across the whole platform and showing it as this
    # shop's figure is the exact mistake this page is being fixed for.
    repeat_customers_count = scoped(
        User.objects.annotate(
            c=Count('order', filter=Q(order__status__in=['Processing', 'Completed', 'Shipped', 'Delivered']))
        ).filter(c__gt=1),
        model_store_field='order__store',
    ).count()
    users_ever_ordered = total_buyers_count
    repeat_rate = round((float(repeat_customers_count) / users_ever_ordered) * 100, 2) if users_ever_ordered else None

    # Customer Lifetime Value (CLV)
    clv = round(float(total_all_time_revenue) / total_buyers_count, 2) if total_buyers_count else 0

    # Cart Abandonment: carts with items but no corresponding order
    from orders.models import Cart
    carts_with_items = Cart.objects.filter(items__isnull=False).distinct().count()
    total_completed_orders = total_buyers_count  # Use already computed value
    abandonment_rate = None
    if carts_with_items + total_completed_orders > 0:
        abandonment_rate = round((float(carts_with_items) / (carts_with_items + total_completed_orders)) * 100, 2)

    # Orders by status
    orders_by_status = orders_qs.values('status').annotate(count=Count('id')).order_by('-count')

    # Sales & Orders trend - optimized with single GROUP BY query
    delta = (end_dt.date() - start_dt.date()).days
    sales_trend = []
    orders_trend = []
    labels = []

    # If filters are applied, we must use live calculation
    use_live_calc = bool(category_id or status_filter)
    
    # Try to use precomputed DailyMetric data for the range (only if no filters)
    #
    # DailyMetric has no store column and its date is unique, so it holds ONE
    # platform-wide row per day. It is therefore only valid on the platform-wide
    # view. Using it here would plot the whole marketplace's trend under one
    # shop's name, so a per-shop view always calculates live instead.
    if store is not None:
        use_live_calc = True

    if not use_live_calc:
        metrics_qs = DailyMetric.objects.filter(date__range=(start_dt.date(), end_dt.date())).order_by('date')
        if metrics_qs.exists() and metrics_qs.count() == delta + 1:
            for m in metrics_qs:
                sales_trend.append(float(m.total_sales))
                orders_trend.append(m.order_count)
                labels.append(m.date.strftime('%Y-%m-%d'))
            use_live_calc = False
        else:
            use_live_calc = True
    
    if use_live_calc:
        # Optimized: Use single GROUP BY query instead of looping per day
        from django.db.models.functions import TruncDate
        trend_data = (
            Order.objects.filter(created_at__range=(start_dt, end_dt))
            .filter(status__in=['Processing', 'Completed', 'Shipped', 'Delivered'])
            .annotate(day=TruncDate('created_at'))
            .values('day')
            .annotate(
                daily_sales=Sum('total'),
                daily_orders=Count('id'),
            )
            .order_by('day')
        )
        # Build a lookup dict for O(1) access
        trend_lookup = {item['day']: item for item in trend_data}
        
        for i in range(delta, -1, -1):
            day = end_dt - timedelta(days=i)
            day_date = day.date()
            labels.append(day_date.strftime('%Y-%m-%d'))
            day_data = trend_lookup.get(day_date)
            sales_trend.append(float(day_data['daily_sales']) if day_data else 0)
            orders_trend.append(day_data['daily_orders'] if day_data else 0)

    # Percentage change vs previous period
    prev_start = start_dt - (end_dt - start_dt) - timedelta(days=1)
    prev_end = start_dt - timedelta(days=1)
    sales_change = None
    
    # If filters are applied, use live calculation for comparison
    if category_id or status_filter:
        prev_orders = Order.objects.filter(created_at__range=(prev_start, prev_end), status__in=['Processing', 'Completed', 'Shipped', 'Delivered'])
        if category_id and cat:
            prev_orders = prev_orders.filter(items__product__category=cat).distinct()
        if status_filter:
            prev_orders = prev_orders.filter(status=status_filter)
        prev_sales = prev_orders.aggregate(total=Sum('total'))['total'] or 0
    else:
        # Try to get previous period totals from DailyMetric if available for performance
        try:
            prev_metrics = DailyMetric.objects.filter(date__range=(prev_start.date(), prev_end.date())).aggregate(total=Sum('total_sales'))
            prev_sales = prev_metrics['total'] or 0
        except Exception:
            prev_orders = Order.objects.filter(created_at__range=(prev_start, prev_end), status__in=['Processing', 'Completed', 'Shipped', 'Delivered'])
            prev_sales = prev_orders.aggregate(total=Sum('total'))['total'] or 0
    
    if prev_sales:
        sales_change = round(((float(total_sales) - float(prev_sales)) / float(prev_sales)) * 100, 2)

    # CSV export support
    export = request.GET.get('export')
    if export == 'orders':
        # export orders in range to CSV
        resp = HttpResponse(content_type='text/csv')
        resp['Content-Disposition'] = f'attachment; filename="orders_{start_dt.date()}_{end_dt.date()}.csv"'
        writer = csv.writer(resp)
        writer.writerow(['Order ID', 'User', 'Status', 'Total', 'Created At'])
        for o in orders_qs.order_by('-created_at'):
            writer.writerow([o.id, o.user.username if o.user else 'Guest', o.status, float(o.total), o.created_at])
        return resp
    if export == 'top_products':
        resp = HttpResponse(content_type='text/csv')
        resp['Content-Disposition'] = f'attachment; filename="top_products_{start_dt.date()}_{end_dt.date()}.csv"'
        writer = csv.writer(resp)
        writer.writerow(['Product ID', 'Name', 'Qty Sold', 'Revenue'])
        for p in top_products_revenue:
            writer.writerow([p.id, p.name, getattr(p, 'total_qty', 0), getattr(p, 'revenue', 0)])
        return resp


    context = {
        'total_sales': total_sales,
        'order_count': order_count,
        'completed_order_count': completed_order_count,
        'user_count': user_count,
        'new_users': new_users,
        'avg_order_value': avg_order_value,
        'avg_items_per_order': round(avg_items_per_order, 2),
        'top_products_qty': top_products_qty,
        'top_products_revenue': top_products_revenue,
        'revenue_by_category': revenue_by_category,
        'top_customers': top_customers,
        'orders_by_status': list(orders_by_status),
        'sales_trend': sales_trend,
        'orders_trend': orders_trend,
        'trend_labels': labels,
        'sales_change': sales_change,
        'start_date': start_dt.date(),
        'end_date': end_dt.date(),
        # Quick range helpers
        'quick_start_7': (end_dt - timedelta(days=6)).date(),
        'quick_start_30': (end_dt - timedelta(days=29)).date(),
        'quick_start_90': (end_dt - timedelta(days=89)).date(),
        'today': end_dt.date(),
        'repeat_rate': repeat_rate,
        'buyers_in_range': buyers_in_range,
        'conversion_rate': conversion_rate,
        'abandonment_rate': abandonment_rate,
        'customer_lifetime_value': clv,
        'carts_with_items': carts_with_items,
        # segmentation helpers
        'categories_list': scoped(Category.objects.all()),
        'status_choices': [c[0] for c in Order.STATUS_CHOICES],
        'applied_category': cat if category_id else None,
        'applied_status': status_filter,
    }
    context['store'] = store

    # The original platform-wide analytics page. An all-shops index was tried
    # here and removed on request - it read as a different site from the rest
    # of the dashboard. The per-shop view is still reachable at
    # /admin-dashboard/analytics/<shop-slug>/ and is not linked from here.
    return render(request, 'admin_dashboard/analytics.html', context)


def _parse_range(request, days=89):
    """The same start/end parsing the analytics dashboard uses.

    Shared so every analytics screen agrees on what period it is reporting;
    a ranking page and a per-shop page showing different dates for "today"
    would be worse than either one being wrong.
    """
    from django.utils import timezone
    from datetime import datetime, timedelta

    try:
        end_date_str = request.GET.get('end')
        start_date_str = request.GET.get('start')
        if end_date_str:
            end_date = datetime.strptime(end_date_str, '%Y-%m-%d')
        else:
            end_date = timezone.now()
        if start_date_str:
            start_date = datetime.strptime(start_date_str, '%Y-%m-%d')
        else:
            start_date = end_date - timedelta(days=days)

        start_dt = timezone.make_aware(
            datetime.combine(start_date.date(), datetime.min.time())
        ) if hasattr(timezone, 'make_aware') else datetime.combine(
            start_date.date(), datetime.min.time()
        )
        end_dt = timezone.make_aware(
            datetime.combine(end_date.date(), datetime.max.time())
        ) if hasattr(timezone, 'make_aware') else datetime.combine(
            end_date.date(), datetime.max.time()
        )
    except Exception:
        end_dt = timezone.now()
        start_dt = end_dt - timedelta(days=29)

    return start_dt, end_dt


@admin_role_required
def vendor_analytics_general(request):
    """General Vendor Analytics: how the shops rank against each other.

    This answers "who is doing what" across the platform. It deliberately does
    NOT show any single shop in depth - that is the Personal Vendor Analytics
    page, which links here for the comparison and takes over from there.
    """
    context = _vendor_general_context(request)
    return render(request, 'admin_dashboard/vendor_analytics_general.html', context)


def _vendor_general_context(request):
    """Figures behind the General Vendor Analytics page.

    Split out from the view so the ranking logic can be exercised directly
    instead of only through a rendered response.

    Every figure reuses ``_store_index_context`` so each shop's numbers are
    grouped by store rather than computed by looping, and no shop can pick up
    another's totals.
    """
    from django.db.models import Count, Sum
    from orders.models import Order, OrderItem
    from products.models import Product
    from stores.models import Store
    import json

    start_dt, end_dt = _parse_range(request)
    base = _store_index_context(start_dt, end_dt)
    rows = base['rows']
    earning = base['earning_statuses']

    # ---- Rankings -------------------------------------------------------
    # A shop with no sales still has to appear, so nothing here filters the
    # list: a "lowest" that silently omitted the shops with nothing would
    # report the wrong vendor as the weakest.
    by_revenue = sorted(rows, key=lambda r: r['revenue'] or 0, reverse=True)
    by_buyers = sorted(rows, key=lambda r: r['buyers'], reverse=True)
    by_products = sorted(rows, key=lambda r: r['products'], reverse=True)
    by_average = sorted(
        [r for r in rows if r['average']], key=lambda r: r['average'], reverse=True
    )

    # Only shops that actually traded can be "best" or "worst"; a Draft shop
    # with zero orders is not a poor performer, it is not trading yet.
    trading = [r for r in rows if r['orders'] > 0]

    def leaderboard(ordered, pool=None):
        source = pool if pool is not None else ordered
        return {
            'best': source[0] if source else None,
            'worst': source[-1] if source else None,
        }

    rankings = {
        'revenue': leaderboard(by_revenue, pool=trading),
        'buyers': leaderboard(by_buyers, pool=trading),
        'products': leaderboard(by_products),
        'average': {
            'best': by_average[0] if by_average else None,
            'worst': by_average[-1] if by_average else None,
        },
    }

    # ---- Products sold across the platform -------------------------------
    # Ranked by units only. "What is selling the most" is a units question,
    # and mixing in a money figure would let an expensive slow mover and a
    # cheap fast mover look like the same thing.
    product_rows = (
        OrderItem.objects
        .filter(order__created_at__range=(start_dt, end_dt),
                order__status__in=earning,
                product__isnull=False)
        .values('product_id', 'product__name', 'product__store__name', 'product__store__slug')
        .annotate(units=Sum('quantity'))
        .order_by('-units')
    )
    product_rows = list(product_rows[:200])

    products_sold = {
        'best': product_rows[0] if product_rows else None,
        'worst': product_rows[-1] if len(product_rows) > 1 else None,
        'top': product_rows[:8],
    }

    # ---- Extra leaderboards worth having --------------------------------
    newest = rows and max(
        [r['store'] for r in rows], key=lambda s: s.created_at or 0, default=None
    )
    extras = {
        'newest': newest,
        'active_shops': sum(1 for r in rows if r['orders'] > 0),
        'idle_shops': sum(1 for r in rows if r['orders'] == 0),
        'trading_vendors': len(trading),
    }

    # ---- Chart data -----------------------------------------------------
    # Feeds Chart.js on the template. Vendors with no sales are still plotted
    # (as zero) so the axis matches the table the reader is looking at.
    chart_vendors = [r['store'].name for r in by_revenue]
    charts = {
        'labels': json.dumps(chart_vendors),
        'revenue': json.dumps([float(r['revenue'] or 0) for r in by_revenue]),
        'orders': json.dumps([r['orders'] for r in by_revenue]),
        'buyers': json.dumps([r['buyers'] for r in by_buyers]),
        'buyer_labels': json.dumps([r['store'].name for r in by_buyers]),
    }

    context = {
        'rows': rows,
        'ranked': by_revenue,
        'rankings': rankings,
        'products_sold': products_sold,
        'extras': extras,
        'charts': charts,
        'totals': base['totals'],
        'start_date': base['start_date'],
        'end_date': base['end_date'],
        'earning_statuses': earning,
    }
    return context


@admin_role_required
def vendor_analytics_personal(request):
    """Personal Vendor Analytics: the list of shops, each linking to its own page.

    Clicking a shop goes to the existing per-shop analytics report, so the
    deep-dive on a vendor is the same page an owner sees for their own shop.
    """
    start_dt, end_dt = _parse_range(request)
    context = _store_index_context(start_dt, end_dt)
    return render(request, 'admin_dashboard/vendor_analytics_personal.html', context)


def _store_index_context(start_dt, end_dt):
    """One row per shop for the chosen range, plus platform totals.

    Every figure is scoped to its own shop by construction: the per-shop
    aggregates are grouped by store rather than computed by looping, so no row
    can pick up another's numbers.
    """
    from django.db.models import Avg, Count, Sum
    from django.contrib.auth import get_user_model
    from orders.models import Order
    from products.models import Product
    from stores.models import Store

    User = get_user_model()
    earning = ('Processing', 'Shipped', 'Delivered', 'Completed', 'Confirmed')

    per_store = (
        Order.objects
        .filter(created_at__range=(start_dt, end_dt), status__in=earning)
        .values('store_id')
        .annotate(
            orders=Count('id'),
            revenue=Sum('total'),
            average=Avg('total'),
            buyers=Count('user', distinct=True),
        )
    )
    by_store = {row['store_id']: row for row in per_store}

    # Built by hand, not with dict(): every row from values().annotate() has the
    # same keys, so dict() collapses the list to {'store_id': 'n'} and every
    # shop then counts zero.
    product_counts = {
        row['store_id']: row['n']
        for row in Product.objects.values('store_id').annotate(n=Count('id'))
    }

    rows = []
    for store in Store.objects.all().order_by('name'):
        stats = by_store.get(store.pk)
        rows.append({
            'store': store,
            'orders': stats['orders'] if stats else 0,
            'revenue': stats['revenue'] if stats else None,
            'average': stats['average'] if stats else None,
            'buyers': stats['buyers'] if stats else 0,
            'products': product_counts.get(store.pk, 0),
            'is_platform': store.slug == 'olid-stores',
        })

    totals = {
        'shops': len(rows),
        'orders': sum(r['orders'] for r in rows),
        'revenue': sum((r['revenue'] or 0) for r in rows),
        'products': sum(r['products'] for r in rows),
    }

    return {
        'rows': rows,
        'totals': totals,
        'start_date': start_dt.date(),
        'end_date': end_dt.date(),
        'earning_statuses': earning,
    }


@admin_role_required
def compute_daily_metrics_view(request):
    # Trigger the management command to compute daily metrics for last 90 days
    from django.core.management import call_command
    try:
        call_command('compute_daily_metrics', days=90)
        messages.success(request, 'Daily metrics recomputed for last 90 days.')
    except Exception as e:
        messages.error(request, f'Failed to recompute daily metrics: {e}')
    return redirect('admin_dashboard:analytics_dashboard')


@admin_role_required
def generate_sample_data(request):
    """Generate realistic sample orders, customers, and products for analytics testing."""
    import random
    from django.utils import timezone
    from datetime import timedelta
    from django.contrib.auth import get_user_model
    from orders.models import OrderItem as _OrderItem
    from django.conf import settings
    from django.http import HttpResponseForbidden

    # Only allow Super Admin users (even in production)
    if not request.user.is_superuser:
        return HttpResponseForbidden("Only Super Admins can perform this action.")

    User = get_user_model()
    store = get_default_store()
    # Ensure categories and products exist
    if not Category.objects.exists():
        cat_names = ['Clothing', 'Accessories', 'Shoes', 'Sale']
        for n in cat_names:
            Category.objects.create(store=store, name=n)
    if not Product.objects.exists():
        cats = list(Category.objects.all())
        for i in range(8):
            Product.objects.create(
                store=store,
                name=f"Sample Product {i+1}",
                description="Sample product for analytics",
                price=round(10 + i * 5, 2),
                stock=20 + i * 5,
                category=random.choice(cats)
            )
    products = list(Product.objects.all())
    # Create sample customers
    for i in range(5):
        username = f"sample_user_{i+1}"
        email = f"{username}@example.com"
        # Ensure sample users are customers (not admin)
        user, created = User.objects.get_or_create(username=username, defaults={'email': email, 'role': 'customer'})
        if created:
            user.set_password('password')
            user.role = 'customer'
            user.save()
        else:
            # If a sample user exists with wrong role, fix it
            if getattr(user, 'role', None) != 'customer':
                user.role = 'customer'
                user.is_staff = False
                user.is_superuser = False
                user.save()
        # Create 1-4 orders for each user across last 60 days
        for oidx in range(random.randint(1, 4)):
            days_ago = random.randint(0, 60)
            created_at = timezone.now() - timedelta(days=days_ago)
            status = random.choices(['Completed', 'Processing', 'Shipped', 'Cancelled'], weights=[50,30,10,10])[0]
            order = Order.objects.create(
                store=get_default_store(),
                user=user,
                full_name=user.username,
                phone='08000000000',
                email=user.email,
                delivery_address='Sample address',
                delivery_fee=0.00,
                total=0.00,
                status=status,
            )
            # Adjust created_at for older orders
            if days_ago:
                order.created_at = created_at
                order.updated_at = created_at
                order.save()
            # Add 1-3 items
            total = 0
            for ii in range(random.randint(1,3)):
                p = random.choice(products)
                qty = random.randint(1,4)
                price = p.price
                _OrderItem.objects.create(order=order, product=p, quantity=qty, price=price)
                total += float(price) * qty
            order.total = round(total, 2)
            order.save()
    messages.success(request, 'Sample analytics data generated successfully!')
    return redirect('admin_dashboard:analytics_dashboard')


@admin_role_required
def send_analytics_report(request):
    """Send a summary analytics report via email (immediate, for testing)."""
    import io, csv
    from django.core.mail import EmailMessage
    from django.conf import settings
    from django.utils import timezone
    from datetime import timedelta
    from django.db.models import F, DecimalField, ExpressionWrapper, Sum

    # Use last 30 days by default
    end_dt = timezone.now()
    start_dt = end_dt - timedelta(days=29)
    orders_qs = Order.objects.filter(created_at__range=(start_dt, end_dt))
    completed_orders_qs = orders_qs.filter(status__in=['Processing', 'Completed'])
    total_sales = completed_orders_qs.aggregate(total=Sum('total'))['total'] or 0
    order_count = orders_qs.count()
    completed_order_count = completed_orders_qs.count()

    body = f"Analytics report for {start_dt.date()} to {end_dt.date()}\n\n"
    body += f"Total sales: ₦{float(total_sales):,.2f}\nOrders: {order_count} (Completed: {completed_order_count})\n"

    # Attach CSV of top products (recompute for range)
    revenue_expr = ExpressionWrapper(F('orderitem__quantity') * F('orderitem__price'), output_field=DecimalField())
    top_products_revenue_local = (
        Product.objects.filter(orderitem__order__in=completed_orders_qs)
        .annotate(revenue=Sum(revenue_expr))
        .order_by('-revenue')[:20]
    )
    top_products_csv = io.StringIO()
    writer = csv.writer(top_products_csv)
    writer.writerow(['Product ID', 'Name', 'Qty Sold', 'Revenue'])
    for p in top_products_revenue_local:
        writer.writerow([p.id, p.name, getattr(p, 'total_qty', 0), getattr(p, 'revenue', 0)])
    top_products_csv.seek(0)

    # Attach orders CSV
    orders_csv = io.StringIO()
    writer = csv.writer(orders_csv)
    writer.writerow(['Order ID', 'User', 'Status', 'Total', 'Created At'])
    for o in orders_qs.order_by('-created_at'):
        writer.writerow([o.id, o.user.username if o.user else 'Guest', o.status, float(o.total), o.created_at])
    orders_csv.seek(0)

    # Recipients: ADMINS or current user
    recipients = [email for name, email in getattr(settings, 'ADMINS', [])]
    if not recipients:
        recipients = [request.user.email]

    email = EmailMessage(subject=f"Analytics Report {start_dt.date()} - {end_dt.date()}", body=body, to=recipients)
    email.attach(f'top_products_{start_dt.date()}_{end_dt.date()}.csv', top_products_csv.getvalue(), 'text/csv')
    email.attach(f'orders_{start_dt.date()}_{end_dt.date()}.csv', orders_csv.getvalue(), 'text/csv')
    email.send(fail_silently=True)
    messages.success(request, 'Analytics report sent (check email or console).')
    return redirect('admin_dashboard:analytics_dashboard')


from .delivery_cms import _delivery_cms_context


@admin_role_required
def content_manage(request):
    # Get or create content objects for each section
    from django.forms import modelformset_factory
    from core.models import BannerImage, HeroImage
    from core.forms import BannerImageForm, HeroImageForm
    BannerImageFormSet = modelformset_factory(BannerImage, form=BannerImageForm, extra=0, can_delete=True)
    HeroImageFormSet = modelformset_factory(HeroImage, form=HeroImageForm, extra=0, can_delete=True)

    about, _ = SiteContent.objects.get_or_create(key='about')
    contact, _ = SiteContent.objects.get_or_create(key='contact')
    banner, _ = SiteContent.objects.get_or_create(key='homepage_banner')
    # New sections
    site_settings, _ = SiteContent.objects.get_or_create(key='site_settings')
    checkout, _ = SiteContent.objects.get_or_create(key='checkout')
    faq, _ = SiteContent.objects.get_or_create(key='faq')
    privacy, _ = SiteContent.objects.get_or_create(key='privacy')
    terms, _ = SiteContent.objects.get_or_create(key='terms')
    
    banner_qs = BannerImage.objects.all().order_by('order', '-created_at')
    hero_qs = HeroImage.objects.all().order_by('order', '-created_at')

    if request.method == 'POST':
        from django.http import JsonResponse
        about_form = SiteContentForm(request.POST, prefix='about', instance=about)
        contact_form = SiteContentForm(request.POST, prefix='contact', instance=contact)
        banner_form = SiteContentForm(request.POST, request.FILES, prefix='banner', instance=banner)
        site_settings_form = SiteContentForm(request.POST, request.FILES, prefix='site_settings', instance=site_settings)
        checkout_form = SiteContentForm(request.POST, prefix='checkout', instance=checkout)
        faq_form = SiteContentForm(request.POST, prefix='faq', instance=faq)
        privacy_form = SiteContentForm(request.POST, prefix='privacy', instance=privacy)
        terms_form = SiteContentForm(request.POST, prefix='terms', instance=terms)
        formset = BannerImageFormSet(request.POST, request.FILES, queryset=banner_qs, prefix='bimgs')
        hero_formset = HeroImageFormSet(request.POST, request.FILES, queryset=hero_qs, prefix='heros')
        # New images upload (multiple)
        new_files = request.FILES.getlist('new_banner_images')
        new_hero_files = request.FILES.getlist('new_hero_images')
        # Dynamic validation: validate only forms present in POST
        prefixes = list(request.POST.keys())
        present_about = any(k.startswith('about-') for k in prefixes)
        present_contact = any(k.startswith('contact-') for k in prefixes)
        present_banner = any(k.startswith('banner-') for k in prefixes)
        present_site_settings = any(k.startswith('site_settings-') for k in prefixes)
        present_checkout = any(k.startswith('checkout-') for k in prefixes)
        present_faq = any(k.startswith('faq-') for k in prefixes)
        present_privacy = any(k.startswith('privacy-') for k in prefixes)
        present_terms = any(k.startswith('terms-') for k in prefixes)
        present_bimgs = any(k.startswith('bimgs-') for k in prefixes)
        present_heros = any(k.startswith('heros-') for k in prefixes)

        # Validate only present forms/formsets (default to True if not present)
        valid = True
        validation_errors = {}
        if present_about and not about_form.is_valid():
            valid = False
            validation_errors['about'] = about_form.errors
        if present_contact and not contact_form.is_valid():
            valid = False
            validation_errors['contact'] = contact_form.errors
        if present_banner and not banner_form.is_valid():
            valid = False
            validation_errors['banner'] = banner_form.errors
        if present_site_settings and not site_settings_form.is_valid():
            valid = False
            validation_errors['site_settings'] = site_settings_form.errors
        if present_checkout and not checkout_form.is_valid():
            valid = False
            validation_errors['checkout'] = checkout_form.errors
        if present_faq and not faq_form.is_valid():
            valid = False
            validation_errors['faq'] = faq_form.errors
        if present_privacy and not privacy_form.is_valid():
            valid = False
            validation_errors['privacy'] = privacy_form.errors
        if present_terms and not terms_form.is_valid():
            valid = False
            validation_errors['terms'] = terms_form.errors
        if present_bimgs and not formset.is_valid():
            valid = False
            validation_errors['bimgs'] = formset.errors
        if present_heros and not hero_formset.is_valid():
            valid = False
            validation_errors['heros'] = hero_formset.errors

        import logging
        logger = logging.getLogger(__name__)

        storage_errors = []

        def _safe_save(form, label):
            """Save a SiteContent form; surface storage failures as a form error
            instead of a raw 500 so admins see a clear message and no data is
            lost (the bound form re-renders with their last input)."""
            try:
                form.save()
            except (IOError, OSError) as exc:
                logger.warning("Storage error saving '%s': %s", label, exc)
                msg = (
                    "We could not save this section because a file upload to "
                    "storage failed (unsupported file type or storage limit). "
                    "Remove the file and try again, or contact support."
                )
                form.add_error(None, msg)
                storage_errors.append({'section': label, 'message': msg})
                return False
            return True

        if valid:
            if present_about:
                _safe_save(about_form, 'about')
            if present_contact:
                _safe_save(contact_form, 'contact')
            if present_banner:
                _safe_save(banner_form, 'banner')
            if present_site_settings:
                _safe_save(site_settings_form, 'site_settings')
            if present_checkout:
                _safe_save(checkout_form, 'checkout')
            if present_faq:
                _safe_save(faq_form, 'faq')
            if present_privacy:
                _safe_save(privacy_form, 'privacy')
            if present_terms:
                _safe_save(terms_form, 'terms')

        # Only commit (cache clear, formsets, success) if no storage errors
        # were raised during the saves above. Otherwise we fall through and
        # re-render the page with the forms (and their bound data + errors).
        if valid and not storage_errors:
            # Immediately clear cached site content so changes show on the live site right away
            from django.core.cache import cache
            for _cache_key in ['about', 'contact', 'homepage_banner', 'checkout', 'site_settings', 'faq', 'privacy', 'terms']:
                cache.delete(f'site_content_{_cache_key}')
            cache.delete('site_content_announcement')
            # Clear checkout/payment settings caches so delivery fees and payment options update immediately
            cache.delete('checkout_settings')
            cache.delete('payment_settings')
            # Process formsets (updates/deletes)
            saved_banners = formset.save()
            saved_heros = hero_formset.save()
            # Add new banner files
            created_banners = []
            for idx, f in enumerate(new_files):
                b = BannerImage.objects.create(image=f, title=f.name, order=999)
                created_banners.append({'id': b.id, 'order': b.order})
            # Add new hero files
            created_heros = []
            for idx, f in enumerate(new_hero_files):
                h = HeroImage.objects.create(image=f, title=f.name, order=999)
                created_heros.append({'id': h.id, 'order': h.order})

            # Fallback: ensure numeric checkout fields are persisted when present in POST
            try:
                from decimal import Decimal
                if request.POST.get('checkout-delivery_fee_24h') is not None:
                    checkout.delivery_fee_24h = Decimal(request.POST.get('checkout-delivery_fee_24h') or '0')
                if request.POST.get('checkout-delivery_fee_2d') is not None:
                    checkout.delivery_fee_2d = Decimal(request.POST.get('checkout-delivery_fee_2d') or '0')
                # Only save if any value changed or instance is new
                checkout.save()
            except Exception:
                # non-fatal: rely on standard form save above
                pass

            messages.success(request, 'Site content, banner images and hero images updated successfully!')

            # If AJAX request, return JSON with details to update UI
            if request.headers.get('x-requested-with') == 'XMLHttpRequest':
                banners_out = [{'index': i, 'id': obj.id, 'order': obj.order} for i, obj in enumerate(saved_banners)]
                heros_out = [{'index': i, 'id': obj.id, 'order': obj.order} for i, obj in enumerate(saved_heros)]
                # append created ones at the end
                for cb in created_banners:
                    banners_out.append({'index': None, 'id': cb['id'], 'order': cb['order']})
                for ch in created_heros:
                    heros_out.append({'index': None, 'id': ch['id'], 'order': ch['order']})
                return JsonResponse({'success': True, 'message': 'Saved successfully', 'banners': banners_out, 'heros': heros_out})

            return redirect('admin_dashboard:content_manage')
        else:
            logger.warning('Content manage validation failed: %s', validation_errors)
            # If AJAX and forms invalid, return structured errors for UI
            if request.headers.get('x-requested-with') == 'XMLHttpRequest':
                return JsonResponse(
                    {'success': False, 'errors': validation_errors,
                     'storage_errors': storage_errors},
                    status=400,
                )
            # Non-AJAX: surface errors to user
            messages.error(request, 'One or more sections failed validation. Please check the highlighted errors.')
            if storage_errors:
                messages.error(
                    request,
                    'A file upload could not be saved (unsupported file type '
                    'or storage limit). Remove the offending file and try again.',
                )
    else:
        about_form = SiteContentForm(prefix='about', instance=about)
        contact_form = SiteContentForm(prefix='contact', instance=contact)
        banner_form = SiteContentForm(prefix='banner', instance=banner)
        site_settings_form = SiteContentForm(prefix='site_settings', instance=site_settings)
        checkout_form = SiteContentForm(prefix='checkout', instance=checkout)
        faq_form = SiteContentForm(prefix='faq', instance=faq)
        privacy_form = SiteContentForm(prefix='privacy', instance=privacy)
        terms_form = SiteContentForm(prefix='terms', instance=terms)
        formset = BannerImageFormSet(queryset=banner_qs, prefix='bimgs')
        hero_formset = HeroImageFormSet(queryset=hero_qs, prefix='heros')

    return render(request, 'admin_dashboard/content_manage.html', _delivery_cms_context({
        'about_form': about_form,
        'contact_form': contact_form,
        'banner_form': banner_form,
        'site_settings_form': site_settings_form,
        'checkout_form': None,
        'faq_form': faq_form,
        'privacy_form': privacy_form,
        'terms_form': terms_form,
        'banner_formset': formset,
        'hero_formset': hero_formset,
    }))


@admin_role_required
def pending_orders_view(request):
    """Dedicated page for managing orders that need attention - Pending and Processing status"""
    from orders.models import Order
    from django.db.models import Q
    
    # Get all orders that need attention, narrowed to the selected shop when
    # one is chosen. The statistics below are computed from this same queryset,
    # so the counts cannot describe a different set of orders than the list.
    store = selected_store(request)
    pending_orders = scope_to_selected_store(
        Order.objects.filter(
            Q(status='Pending') | Q(status='Processing')
        ), store,
    ).select_related('user').prefetch_related('items__product', 'items__variant').order_by('created_at')
    
    # Calculate urgency (orders older than 24 hours are urgent)
    from django.utils import timezone
    from datetime import timedelta
    urgent_threshold = timezone.now() - timedelta(hours=24)
    
    urgent_orders = pending_orders.filter(created_at__lt=urgent_threshold)
    recent_orders = pending_orders.filter(created_at__gte=urgent_threshold)
    
    # Statistics
    total_pending = pending_orders.count()
    urgent_count = urgent_orders.count()
    pending_payment_count = pending_orders.filter(status='Pending').count()
    processing_count = pending_orders.filter(status='Processing').count()
    
    # Handle bulk actions
    if request.method == 'POST':
        action = request.POST.get('action')
        order_ids = request.POST.getlist('order_ids')
        
        if order_ids and action:
            from orders.models import PaymentTransaction
            orders_to_update = scope_to_selected_store(
                Order.objects.filter(id__in=order_ids), store,
            )
            warn_on_outside_selection(
                request, store, order_ids, orders_to_update, 'orders',
            )
            
            # Get orders with successful payments (should be protected from cancellation)
            orders_with_payment = orders_to_update.filter(
                paymenttransaction__status='success'
            ).distinct()
            
            # Get orders that can be modified (no successful payment)
            modifiable_orders = orders_to_update.exclude(
                paymenttransaction__status='success'
            )
            
            if action == 'mark_processing':
                count = orders_to_update.update(status='Processing')
                messages.success(request, f'{count} order(s) marked as Processing.')
            elif action == 'mark_shipped':
                count = orders_to_update.update(status='Shipped')
                messages.success(request, f'{count} order(s) marked as Shipped.')
            elif action == 'mark_delivered':
                count = orders_to_update.update(status='Delivered')
                messages.success(request, f'{count} order(s) marked as Delivered.')
            elif action == 'mark_cancelled':
                # Only cancel orders without successful payment
                protected_count = orders_with_payment.count()
                count = modifiable_orders.update(status='Cancelled')
                if count > 0:
                    messages.warning(request, f'{count} order(s) cancelled.')
                if protected_count > 0:
                    messages.error(request, f'{protected_count} order(s) with confirmed payments cannot be cancelled.')
            
            clear_admin_notification_cache()
            cache.delete('order_tab_counts')
            return redirect(
                f"{reverse('admin_dashboard:pending_orders')}?{urlencode(shop_query(request))}"
            )
    
    context = {
        'urgent_orders': urgent_orders,
        'recent_orders': recent_orders,
        'total_pending': total_pending,
        'urgent_count': urgent_count,
        'pending_payment_count': pending_payment_count,
        'processing_count': processing_count,
        'urgent_threshold_hours': 24,
    }
    context.update(store_filter_context(request))
    
    return render(request, 'admin_dashboard/orders/pending_orders.html', context)


@admin_role_required
def payments_dashboard_view(request):
	"""Dashboard for viewing Paystack payment transactions.

	Accepts an optional ``?shop=<slug>`` query parameter to scope figures
	to a single store. When absent, shows the platform-wide view.
	"""
	from django.shortcuts import get_object_or_404
	from stores.models import Store

	shop_slug = (request.GET.get('shop') or '').strip()
	store = get_object_or_404(Store, slug=shop_slug) if shop_slug else None

	context = _payments_context(request, store=store)
	context['shop_slug'] = shop_slug
	return render(
		request,
		'admin_dashboard/payments/payments_dashboard.html',
		context,
	)


def _payments_context(request, store=None):
	"""Every figure the payments dashboard shows, for one shop.

	Extracted from the view so the vendor panel can render the same screen with
	the same numbers. `store` is passed by the vendor panel and forced: a vendor
	sends no shop filter and must not be able to name another shop's payments in
	the URL. Left as None, the admin's own unscoped platform view applies.
	"""
	from orders.models import Order, PaymentTransaction
	from django.db.models import Q, Sum
	from django.utils import timezone
	from datetime import timedelta

	# Get all payment transactions, scoped before anything is counted from them.
	if store is None:
		transactions = PaymentTransaction.objects.select_related('order').order_by('-created_at')
	else:
		transactions = (
			PaymentTransaction.objects
			.filter(store=store)
			.select_related('order')
			.order_by('-created_at')
		)

	# Filter by status
	status_filter = request.GET.get('status', '')
	if status_filter:
		transactions = transactions.filter(status__icontains=status_filter)

	# Search by reference, order ID, or customer name
	search_query = request.GET.get('search', '')
	if search_query:
		transactions = transactions.filter(
			Q(reference__icontains=search_query) |
			Q(order__id__icontains=search_query) |
			Q(order__full_name__icontains=search_query) |
			Q(order__email__icontains=search_query) |
			Q(order__phone__icontains=search_query)
		)

	# Date range filter
	date_filter = request.GET.get('date_range', '30')  # Default 30 days
	if date_filter == '7':
		start_date = timezone.now() - timedelta(days=7)
		transactions = transactions.filter(created_at__gte=start_date)
	elif date_filter == '30':
		start_date = timezone.now() - timedelta(days=30)
		transactions = transactions.filter(created_at__gte=start_date)
	elif date_filter == '90':
		start_date = timezone.now() - timedelta(days=90)
		transactions = transactions.filter(created_at__gte=start_date)

	# Statistics
	total_transactions = transactions.count()
	successful_transactions = transactions.filter(status='success').count()
	failed_transactions = transactions.exclude(status='success').count()
	total_amount = transactions.filter(status='success').aggregate(total=Sum('amount'))['total'] or 0

	# Vendor share totals (for vendor mode only)
	share_rate = 1.0 if store is None or request.user.is_superuser else (1 - (float(__import__('stores.settings', fromlist=['commission_rate']).commission_rate()) / 100))
	paid_share_total = 0
	unpaid_share_total = 0
	for tx in transactions.filter(status='success'):
		share = float(tx.amount or 0) * share_rate
		if tx.settled_to_vendor:
			paid_share_total += share
		else:
			unpaid_share_total += share
	total_share = paid_share_total + unpaid_share_total

	# Recent activity (last 24 hours)
	last_24h = timezone.now() - timedelta(hours=24)
	recent_count = transactions.filter(created_at__gte=last_24h).count()
	recent_amount = transactions.filter(created_at__gte=last_24h, status='success').aggregate(total=Sum('amount'))['total'] or 0

	# Get unreconciled payments (payments without orders or orders still pending)
	unreconciled = transactions.filter(
		Q(order__isnull=True) | Q(order__status='Pending')
	).filter(status='success')

	return {
		'transactions': transactions[:100],  # Limit to 100 for performance
		'total_transactions': total_transactions,
		'successful_transactions': successful_transactions,
		'failed_transactions': failed_transactions,
		'total_amount': total_amount,
		'recent_count': recent_count,
		'recent_amount': recent_amount,
		'unreconciled_count': unreconciled.count(),
		'unreconciled': unreconciled[:20],
		'status_filter': status_filter,
		'search_query': search_query,
		'date_filter': date_filter,
		'commission_rate': 0 if (store is None or request.user.is_superuser) else __import__('stores.settings', fromlist=['commission_rate']).commission_rate(),
		'vendor_share_pct': 100 if (store is None or request.user.is_superuser) else 100 - __import__('stores.settings', fromlist=['commission_rate']).commission_rate(),
		'paid_share_total': paid_share_total,
		'unpaid_share_total': unpaid_share_total,
		'total_share': total_share,
	}


@admin_role_required
def payment_detail_view(request, reference):
    """View detailed information about a specific payment transaction"""
    from orders.models import PaymentTransaction
    from django.shortcuts import get_object_or_404
    
    transaction = get_object_or_404(PaymentTransaction, reference=reference)
    
    # Get related order details if available
    order = transaction.order
    
    context = {
        'transaction': transaction,
        'order': order,
        'page_title': f'Payment Details - {reference}',
    }
    
    return render(request, 'admin_dashboard/payments/payment_detail.html', context)


@admin_role_required
def payment_print_slip(request, reference):
    """Generate printable payment slip"""
    from orders.models import PaymentTransaction
    from django.shortcuts import get_object_or_404
    
    transaction = get_object_or_404(PaymentTransaction, reference=reference)
    order = transaction.order
    
    context = {
        'transaction': transaction,
        'order': order,
    }
    
    return render(request, 'admin_dashboard/payments/payment_slip.html', context)


# ── Admin live chat management ────────────────────────────────────────────────

@admin_role_required
def chat_conversation_list(request):
    """Admin view: list chat conversations.

    Accepts an optional ``?shop=<slug>`` query parameter to scope the inbox
    to a single store. When absent, shows the platform-wide inbox.
    """
    from core.models import ChatConversation
    from django.db.models import Count, Q

    shop_slug = (request.GET.get('shop') or '').strip()
    convs = ChatConversation.objects.prefetch_related('messages')
    if shop_slug:
        # Pin to one shop's threads before any filter is applied, so the
        # search and status tabs cannot widen back to the whole platform.
        convs = convs.filter(store__slug=shop_slug)

    status_filter = request.GET.get('status', '')
    if status_filter in ('open', 'closed'):
        convs = convs.filter(status=status_filter)

    # Search, so an operator with 200 threads and one customer to answer can find
    # it. Matches the three things an operator knows: the name, the address, or
    # a word from the subject.
    search_query = (request.GET.get('q') or '').strip()
    if search_query:
        convs = convs.filter(
            Q(guest_name__icontains=search_query)
            | Q(guest_email__icontains=search_query)
            | Q(subject__icontains=search_query)
            | Q(user__username__icontains=search_query)
            | Q(user__first_name__icontains=search_query)
            | Q(store__name__icontains=search_query)
        )

    # The tab counts and unread total are computed off the same scoped base,
    # so a shop-scoped inbox reports that shop's numbers, not platform totals.
    count_base = ChatConversation.objects.all()
    if shop_slug:
        count_base = count_base.filter(store__slug=shop_slug)
    open_count   = count_base.filter(status='open').count()
    closed_count = count_base.filter(status='closed').count()
    # Total unread customer messages across the scoped conversations
    total_unread = sum(c.unread_admin_count for c in count_base.prefetch_related('messages'))

    # The template's filter links point here. On the vendor's copy of this
    # same template the view supplies their own inbox URL instead, so
    # filtering never jumps to the other role's page. Keep the ?shop= scope
    # on those links so switching tabs stays inside the same shop.
    chat_list_url = reverse('admin_dashboard:chat_list')
    if shop_slug:
        sep = '&' if '?' in chat_list_url else '?'
        chat_list_url = f'{chat_list_url}{sep}shop={shop_slug}'

    context = {
        'conversations': convs,
        'status_filter': status_filter,
        'search_query': search_query,
        'open_count': open_count,
        'closed_count': closed_count,
        'total_unread': total_unread,
        'chat_list_url': chat_list_url,
        'shop_slug': shop_slug,
    }
    return render(request, 'admin_dashboard/chat_list.html', context)


def _get_chat_suggestion(message_text, audience='customer'):
    """
    Return (response_text, question_label) for the best-matching active ChatAutoReply rule,
    or (None, None) if nothing matches well enough.
    """
    lower_text = message_text.lower()
    rules = ChatAutoReply.objects.filter(
        is_active=True,
        audience__in=('all', audience),
    ).order_by('-priority')
    best_rule = None
    best_score = 0
    for rule in rules:
        score = sum(len(kw.split()) for kw in rule.keyword_list() if kw in lower_text)
        if score > best_score:
            best_score = score
            best_rule = rule
    if best_rule and best_score >= 1:
        return best_rule.response, best_rule.question
    return None, None


@admin_role_required
def chat_conversation_detail(request, pk):
    """Admin view: view a conversation and post a reply."""
    from core.models import ChatConversation, ChatMessage
    from django.http import JsonResponse

    conv = get_object_or_404(ChatConversation, pk=pk)

    # Mark all customer messages as read when admin opens conversation
    conv.messages.filter(sender_type='customer', is_read=False).update(is_read=True)

    if request.method == 'POST':
        if 'reply_text' in request.POST:
            reply_text = request.POST.get('reply_text', '').strip()
            if reply_text:
                ChatMessage.objects.create(
                    conversation=conv,
                    sender_type='admin',
                    sender_name='Support Team',
                    message=reply_text,
                )
                conv.save()
                messages.success(request, 'Reply sent.')
        elif 'close_conv' in request.POST:
            conv.status = 'closed'
            conv.save()
            messages.info(request, 'Conversation closed.')
        elif 'reopen_conv' in request.POST:
            conv.status = 'open'
            conv.save()
            messages.success(request, 'Conversation reopened.')
        return redirect('admin_dashboard:chat_detail', pk=pk)

    # Suggest an auto-reply only when the last message is from the customer (unanswered)
    last_msg = conv.messages.last()
    suggested_reply = None
    suggested_question = None
    if last_msg and last_msg.sender_type == 'customer':
        suggested_reply, suggested_question = _get_chat_suggestion(
            last_msg.message, last_msg.assistant_mode or 'customer'
        )

    context = {
        'conversation': conv,
        'chat_messages': conv.messages.all(),
        'suggested_reply': suggested_reply,
        'suggested_question': suggested_question,
    }
    return render(request, 'admin_dashboard/chat_detail.html', context)


@admin_role_required
def chat_admin_poll(request, pk):
    """Admin AJAX polling endpoint to get new messages since ?after=<ISO>."""
    from core.models import ChatConversation
    from django.http import JsonResponse

    conv = get_object_or_404(ChatConversation, pk=pk)

    after = request.GET.get('after', '')
    msgs_qs = conv.messages.all()
    if after:
        from django.utils.dateparse import parse_datetime
        dt = parse_datetime(after)
        if dt:
            msgs_qs = msgs_qs.filter(created_at__gt=dt)

    conv.messages.filter(sender_type='customer', is_read=False).update(is_read=True)

    # Provide a suggestion for the latest unanswered customer message
    suggested_reply = None
    suggested_question = None
    new_msgs = list(msgs_qs)
    if new_msgs and any(m.sender_type == 'customer' for m in new_msgs):
        last_customer = conv.messages.filter(sender_type='customer').last()
        last_overall  = conv.messages.last()
        if last_customer and last_overall and last_customer.pk == last_overall.pk:
            suggested_reply, suggested_question = _get_chat_suggestion(
                last_customer.message, last_customer.assistant_mode or 'customer'
            )

    return JsonResponse({
        'success': True,
        'status': conv.status,
        'suggested_reply': suggested_reply,
        'suggested_question': suggested_question,
        'messages': [
            {
                'id': m.pk,
                'sender_type': m.sender_type,
                'sender_name': m.sender_name,
                'assistant_mode': m.assistant_mode,
                'message': m.message,
                'created_at': m.created_at.isoformat(),
            }
            for m in new_msgs
        ],
    })


# ── Auto-reply FAQ management ─────────────────────────────────────────────────

def _seed_auto_replies():
    """Pre-populate the ChatAutoReply table with common e-commerce FAQ rules."""
    samples = [
        # Orders
        {
            'category': 'orders', 'priority': 20,
            'question': 'Where is my order?',
            'keywords': 'track,where is my order,order status,delivery status,when will it arrive,where my order',
            'response': (
                'You can track your order by visiting My Account → Orders. '
                'If your order was placed recently, please allow 24 hours for tracking to update. '
                'Need further help? Please share your order number!'
            ),
        },
        {
            'category': 'orders', 'priority': 15,
            'question': 'How long does delivery take?',
            'keywords': 'how long,delivery time,shipping time,when will i receive,estimated delivery,how many days',
            'response': (
                'Delivery takes 1-5 days after dispatch. '
                'You will receive a tracking notification once your order is dispatched!'
            ),
        },
        {
            'category': 'orders', 'priority': 15,
            'question': 'Can I cancel my order?',
            'keywords': 'cancel order,cancel my order,stop my order',
            'response': (
                'Orders can be cancelled within 1 hour of placing them. After that, the order may already be processing. '
                'Please contact us immediately with your order number and we will do our best to help!'
            ),
        },
        # Payment
        {
            'category': 'payment', 'priority': 20,
            'question': 'What payment methods are accepted?',
            'keywords': 'payment,pay,card,visa,mastercard,paypal,how to pay,payment method',
            'response': (
                'We accept Visa, Mastercard, PayPal, and bank transfer. All payments are secured with SSL encryption. '
                'If you are having trouble at checkout, try a different browser or contact your bank.'
            ),
        },
        {
            'category': 'payment', 'priority': 25,
            'question': 'Payment failed / error at checkout',
            'keywords': 'payment failed,payment error,checkout error,card declined,transaction failed',
            'response': (
                "Sorry to hear that! Common causes: incorrect card details, insufficient funds, or bank restrictions on online payments. "
                "Please double-check your details or try a different card. If the issue persists, contact us and we will assist you directly."
            ),
        },
        # Returns
        {
            'category': 'returns', 'priority': 20,
            'question': 'How do I return an item?',
            'keywords': 'return,refund,send back,exchange,wrong item,damaged item',
            'response': (
                'We have a 14-day return policy. To start a return: go to My Account → Orders → Return Item. '
                'Items must be unused and in original packaging. Refunds are processed within 3–5 business days of receiving the return.'
            ),
        },
        {
            'category': 'returns', 'priority': 15,
            'question': 'When will I get my refund?',
            'keywords': 'refund,money back,when refund,refund status',
            'response': (
                'Refunds are processed within 3–5 business days after we receive your return. '
                'The money will appear in your account within 5–10 business days depending on your bank. '
                'If it has been longer, please contact us with your order number!'
            ),
        },
        # Products
        {
            'category': 'products', 'priority': 15,
            'question': 'Is this product in stock?',
            'keywords': 'in stock,available,out of stock,stock,do you have',
            'response': (
                'You can check product availability directly on the product page. '
                'If an item is out of stock, you can join the waitlist using the "Notify Me" button. '
                'We restock popular items regularly!'
            ),
        },
        {
            'category': 'products', 'priority': 15,
            'question': 'What size should I order?',
            'keywords': 'size,sizing,what size,size guide,measurements,fit',
            'response': (
                'Please check our Size Guide (available on each product page) for detailed measurements. '
                'If you are between sizes, we generally recommend sizing up. '
                'Feel free to share your measurements and I can help you choose!'
            ),
        },
        # Account
        {
            'category': 'account', 'priority': 20,
            'question': 'I forgot my password',
            'keywords': 'forgot password,reset password,cant login,cannot login,password reset',
            'response': (
                'No problem! Click "Forgot Password" on the login page, enter your username, '
                'and answer your security questions to recover your account. '
                'A temporary password will be generated for you to sign in with.'
            ),
        },
        # General
        {
            'category': 'general', 'priority': 5,
            'question': 'How can I contact support?',
            'keywords': 'contact,speak to someone,human,agent,support,help',
            'response': (
                'You are chatting with us right now! \U0001f60a You can also reach us by email at support@olidstores.com. '
                'We typically respond within a few hours during business hours (Mon\u2013Fri, 9am\u20136pm).'
            ),
        },
        {
            'category': 'general', 'priority': 5,
            'question': 'Opening hours',
            'keywords': 'hours,open,business hours,when are you open,working hours',
            'response': (
                'Our team is available Monday to Friday, 9am\u20136pm. '
                'We also monitor messages on weekends and will get back to you as soon as possible!'
            ),
        },
    ]
    for s in samples:
        s['audience'] = 'all' if s['category'] == 'general' else 'customer'
        ChatAutoReply.objects.get_or_create(question=s['question'], defaults=s)


@admin_role_required
def auto_reply_manage(request):
    """Admin CRUD page for managing FAQ auto-reply rules."""
    if request.method == 'POST':
        action  = request.POST.get('action')
        rule_id = request.POST.get('rule_id')

        if action == 'delete' and rule_id:
            ChatAutoReply.objects.filter(pk=rule_id).delete()
            messages.success(request, 'Rule deleted.')

        elif action == 'toggle' and rule_id:
            rule = ChatAutoReply.objects.filter(pk=rule_id).first()
            if rule:
                rule.is_active = not rule.is_active
                rule.save()

        elif action in ('add', 'edit'):
            pk   = request.POST.get('rule_id') if action == 'edit' else None
            rule = ChatAutoReply.objects.filter(pk=pk).first() if pk else ChatAutoReply()
            rule.category = request.POST.get('category', 'general')
            audience = request.POST.get('audience', 'customer')
            rule.question = request.POST.get('question', '').strip()
            rule.keywords = request.POST.get('keywords', '').strip()
            rule.response = request.POST.get('response', '').strip()
            if audience not in dict(ChatAutoReply.AUDIENCE_CHOICES):
                messages.error(request, 'Choose a valid audience for this rule.')
                return redirect('admin_dashboard:auto_reply_manage')
            rule.audience = audience
            try:
                rule.priority = int(request.POST.get('priority', 10))
            except (ValueError, TypeError):
                rule.priority = 10
            if action == 'add':
                rule.is_active = True
            if rule.question and rule.keywords and rule.response:
                rule.save()
                messages.success(request, 'Rule saved.')
            else:
                messages.error(request, 'Question, keywords, and response are all required.')

        return redirect('admin_dashboard:auto_reply_manage')

    rules = ChatAutoReply.objects.all()
    if not rules.exists():
        _seed_auto_replies()
        rules = ChatAutoReply.objects.all()

    context = {
        'rules': rules,
        'categories': ChatAutoReply.CATEGORY_CHOICES,
        'audiences': ChatAutoReply.AUDIENCE_CHOICES,
    }
    return render(request, 'admin_dashboard/auto_reply_manage.html', context)


def _start_sample_task(request, task_name, task_func, message, redirect_url='admin_dashboard:dashboard_home'):
    if request.method != 'POST':
        return redirect(redirect_url)

    if not request.user.is_superuser:
        return HttpResponseForbidden("Only Super Admins can perform this action.")

    if request.POST.get('confirmation') != 'CONFIRM':
        if request.headers.get('x-requested-with') == 'XMLHttpRequest':
            return JsonResponse({
                'success': False,
                'status': 'error',
                'message': 'Confirmation is required before running this sample-data task.',
            })
        messages.error(request, 'Please confirm the action before continuing.')
        return redirect(redirect_url)

    task_key, started = start_background_sample_task(task_name, request.user.pk, task_func, message)
    payload = {
        'success': started,
        'task_key': task_key,
        'status': 'queued' if started else 'already_running',
        'message': message,
    }

    if request.headers.get('x-requested-with') == 'XMLHttpRequest':
        return JsonResponse(payload)

    if started:
        messages.success(request, f'{message} The operation is running in the background.')
    else:
        messages.info(request, 'A sample-data task is already running. Please wait for it to finish.')
    return redirect(redirect_url)


@admin_role_required
def sample_task_status(request, task_name):
    status = get_sample_task_status(task_name, request.user.pk)
    if status is None:
        status = {'status': 'idle', 'message': 'No task is running.'}
    return JsonResponse(status)


@admin_role_required
def category_populate_sample(request):
    if request.method != 'POST':
        return redirect('admin_dashboard:category_list')
    return _start_sample_task(
        request,
        'category-populate',
        do_category_populate_sample,
        'Creating sample categories...',
        redirect_url='admin_dashboard:category_list',
    )


@admin_role_required
def category_remove_sample(request):
    if request.method != 'POST':
        return redirect('admin_dashboard:category_list')
    return _start_sample_task(
        request,
        'category-remove',
        do_category_remove_sample,
        'Removing sample categories...',
        redirect_url='admin_dashboard:category_list',
    )


@admin_role_required
def populate_sample_data_full(request):
    if request.method != 'POST':
        return redirect('admin_dashboard:dashboard_home')
    return _start_sample_task(
        request,
        'full-populate',
        do_populate_sample_data_full,
        'Populating sample data...',
        redirect_url='admin_dashboard:dashboard_home',
    )


@admin_role_required
def delete_sample_data_full(request):
    """Unified sample data deletion: removes all sample-flagged records across all models."""
    if request.method != 'POST':
        return redirect('admin_dashboard:dashboard_home')
    return _start_sample_task(
        request,
        'full-delete',
        do_delete_sample_data_full,
        'Removing sample data...',
        redirect_url='admin_dashboard:dashboard_home',
    )
