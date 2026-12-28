from .forms import FeedbackForm
from .models import Feedback
from django.contrib import messages
from django.core.cache import cache
def feedback_view(request):
	if request.method == 'POST':
		form = FeedbackForm(request.POST)
		if form.is_valid():
			feedback = form.save(commit=False)
			if request.user.is_authenticated:
				feedback.user = request.user
			feedback.save()
			messages.success(request, 'Thank you for your feedback!')
			return redirect('users:feedback')
	else:
		form = FeedbackForm()
	return render(request, 'users/feedback.html', {'form': form})
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST, require_GET
from django.shortcuts import render, redirect, get_object_or_404
from django.http import HttpResponse
from django.contrib.auth.views import LoginView, LogoutView
from django.contrib.auth.forms import UserCreationForm
from users.models_notification import Notification
from django.db import models
from django.db.models import Q
from django.core.paginator import Paginator
from django.http import JsonResponse

@login_required
@require_POST
def mark_notification_read(request, pk):
	"""Mark a notification as read and optionally redirect to its action URL."""
	notification = Notification.objects.filter(
		pk=pk,
		user=request.user,
		is_read=False
	).first()

	if notification:
		notification.mark_as_read()
		# Bust the customer notification cache so the bell badge updates immediately
		cache.delete(f'customer_unread_notifications_{request.user.id}')

		# If notification has an action URL, redirect there
		if notification.action_url:
			return redirect(notification.action_url)

	# For AJAX requests, return JSON
	if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
		return JsonResponse({'success': True})

	return redirect('users:notifications')

@login_required
def notifications_view(request):
	"""Display all notifications for the logged-in user."""
	from stores.notifications import cleanup_expired_notifications
	cleanup_expired_notifications()
	notifications = Notification.objects.filter(
		models.Q(user=request.user) | models.Q(user__isnull=True)
	).select_related('user').order_by('-created_at')
	
	# Paginate notifications
	paginator = Paginator(notifications, 20)  # Show 20 notifications per page
	page_number = request.GET.get('page', 1)
	page_obj = paginator.get_page(page_number)
	
	# Count unread notifications
	unread_count = Notification.objects.filter(
		models.Q(user=request.user) | models.Q(user__isnull=True),
		is_read=False
	).count()
	
	return render(request, 'users/notifications.html', {
		'notifications': page_obj,
		'page_obj': page_obj,
		'unread_count': unread_count
	})

from django.contrib.auth import login
from orders.models import Order
from users.models import Wishlist
from products.models import Product
from django.contrib import messages
from users.models_activity import Activity
@login_required
def activity_view(request):
	activities = Activity.objects.filter(user=request.user).order_by('-timestamp')[:20]
	return render(request, 'users/activity.html', {'activities': activities})

@login_required
@require_POST
def mark_all_notifications_read(request):
	"""Mark all notifications as read for the current user."""
	Notification.objects.filter(
		models.Q(user=request.user) | models.Q(user__isnull=True),
		is_read=False
	).update(is_read=True)

	# Bust the customer notification cache so the bell badge updates immediately
	cache.delete(f'customer_unread_notifications_{request.user.id}')

	messages.success(request, 'All notifications marked as read!')
	return redirect('users:notifications')

def is_customer(user):
	return user.is_authenticated and getattr(user, 'role', None) == 'customer'

@login_required
def customer_dashboard(request):
	if request.user.is_superuser or getattr(request.user, 'role', None) == 'admin':
		return redirect('admin_dashboard:dashboard_home')

	from stores.models import StoreMembership
	is_vendor_member = StoreMembership.objects.filter(user=request.user).exists()
	if is_vendor_member:
		# Redirect vendor members to their vendor dashboard
		from stores.models import StoreMembership as SM
		membership = SM.objects.filter(user=request.user).first()
		if membership and membership.store:
			return redirect('stores_vendor:home')
	if getattr(request.user, 'role', None) == 'customer':
		from orders.models import Order
		from users.models import Wishlist
		from users.models_notification import Notification
		from users.models import Address

		order_count = Order.objects.filter(user=request.user).count()
		recent_orders = Order.objects.filter(user=request.user).order_by('-created_at')[:3]
		payment_count = Order.objects.filter(user=request.user).exclude(payment_method__isnull=True).exclude(payment_method='').count()
		receipt_count = Order.objects.filter(user=request.user, receipt__isnull=False).count()
		wishlist_count = 0
		if hasattr(request.user, 'wishlist'):
			wishlist_count = request.user.wishlist.products.count()
		unread_notifications = Notification.objects.filter(user=request.user, is_read=False).count()
		address_count = Address.objects.filter(user=request.user).count()

		return render(request, 'users/dashboard.html', {
			'order_count': order_count,
			'recent_orders': recent_orders,
			'payment_count': payment_count,
			'receipt_count': receipt_count,
			'wishlist_count': wishlist_count,
			'unread_notifications': unread_notifications,
			'address_count': address_count,
		})
	return redirect('core:home')

@login_required
def profile(request):
    # Admins who are also superusers get their profile inside the admin dashboard.
    if getattr(request.user, 'role', None) == 'admin' and request.user.is_superuser:
        return redirect('admin_dashboard:admin_profile')

    from users.models import Profile
    from users.forms import ProfileEditForm
    from orders.models import Order
    profile_obj, _ = Profile.objects.get_or_create(user=request.user)

    # Vendor contact details live on the shop as well as on the account. A
    # vendor can therefore have a valid shop phone while the older account
    # phone field is empty. Resolve the visible contact once and use it for
    # both the banner and the edit form.
    from stores.scopes import vendor_store_for
    vendor_store = vendor_store_for(request.user)
    vendor_stores = [
        membership.store
        for membership in request.user.store_memberships.select_related('store').order_by('store__name')
    ]
    profile_phone = (request.user.phone or '').strip() or (
        (getattr(vendor_store, 'contact_phone', '') or '').strip()
        if vendor_store else ''
    )

    if request.method == 'POST':
        form = ProfileEditForm(request.POST, request.FILES)
        if form.is_valid():
            u = request.user
            # Check email uniqueness (exclude self)
            new_email = form.cleaned_data['email']
            from django.contrib.auth import get_user_model
            User = get_user_model()
            if User.objects.filter(email__iexact=new_email).exclude(pk=u.pk).exists():
                messages.error(request, 'That email address is already in use by another account.')
            else:
                u.first_name = form.cleaned_data.get('first_name', '')
                u.last_name = form.cleaned_data.get('last_name', '')
                u.email = new_email
                u.phone = form.cleaned_data.get('phone', '')
                u.save()
                profile_obj.address = form.cleaned_data.get('address', '')
                if form.cleaned_data.get('avatar'):
                    profile_obj.avatar = form.cleaned_data['avatar']
                profile_obj.save()
                messages.success(request, 'Profile updated successfully!')
                return redirect('users:profile')
    else:
        form = ProfileEditForm(initial={
            'first_name': request.user.first_name,
            'last_name': request.user.last_name,
            'email': request.user.email,
            'phone': profile_phone,
            'address': profile_obj.address,
        })

    order_count = Order.objects.filter(user=request.user).count()
    wishlist_count = 0
    if hasattr(request.user, 'wishlist'):
        wishlist_count = request.user.wishlist.products.count()

    vendor_stats = None
    if vendor_store:
        from orders.models import Order
        orders_qs = Order.objects.filter(store=vendor_store)
        products_qs = vendor_store.products.all()
        vendor_stats = {
            'products_total': products_qs.count(),
            'products_in_stock': products_qs.filter(stock__gt=0).count(),
            'products_low_stock': products_qs.filter(stock__lte=5).count(),
            'orders_total': orders_qs.count(),
            'orders_pending': orders_qs.filter(status='Pending').count(),
            'orders_processing': orders_qs.filter(status='Processing').count(),
            'orders_needing_attention': orders_qs.filter(status__in=['Pending', 'Processing']).count(),
            'orders_completed': orders_qs.filter(status__in=['Completed', 'Delivered']).count(),
        }

    from users.models import SecurityAnswer
    security_answers = (
        SecurityAnswer.objects.filter(user=request.user)
        .select_related('question')
        .order_by('question__question_key')
    )

    return render(request, 'users/profile.html', {
        'form': form,
        'profile': profile_obj,
        'order_count': order_count,
        'wishlist_count': wishlist_count,
        'vendor_store': vendor_store,
        'vendor_stores': vendor_stores,
        'profile_phone': profile_phone,
        'vendor_stats': vendor_stats,
        'security_answers': security_answers,
    })


@login_required
def profile_edit(request):
    """Dedicated profile editor; intentionally avoids modal/overlay state."""
    if getattr(request.user, 'role', None) == 'admin' and request.user.is_superuser:
        return redirect('admin_dashboard:admin_profile')

    from users.models import Profile
    from users.forms import ProfileEditForm
    from django.contrib.auth import get_user_model
    from stores.scopes import vendor_store_for

    profile_obj, _ = Profile.objects.get_or_create(user=request.user)
    vendor_store = vendor_store_for(request.user)
    profile_phone = (request.user.phone or '').strip() or (
        (getattr(vendor_store, 'contact_phone', '') or '').strip()
        if vendor_store else ''
    )

    if request.method == 'POST':
        form = ProfileEditForm(request.POST, request.FILES)
        if form.is_valid():
            User = get_user_model()
            new_email = form.cleaned_data['email']
            if User.objects.filter(email__iexact=new_email).exclude(pk=request.user.pk).exists():
                messages.error(request, 'That email address is already in use by another account.')
            else:
                request.user.first_name = form.cleaned_data.get('first_name', '')
                request.user.last_name = form.cleaned_data.get('last_name', '')
                request.user.email = new_email
                request.user.phone = form.cleaned_data.get('phone', '')
                request.user.save()
                profile_obj.address = form.cleaned_data.get('address', '')
                if form.cleaned_data.get('avatar'):
                    profile_obj.avatar = form.cleaned_data['avatar']
                profile_obj.save()
                messages.success(request, 'Profile updated successfully!')
                return redirect('users:profile')
    else:
        form = ProfileEditForm(initial={
            'first_name': request.user.first_name,
            'last_name': request.user.last_name,
            'email': request.user.email,
            'phone': profile_phone,
            'address': profile_obj.address,
        })

    return render(request, 'users/profile_edit.html', {
        'form': form,
        'profile': profile_obj,
        'profile_phone': profile_phone,
        'vendor_store': vendor_store,
    })

@login_required
def order_history(request):
    order_list = Order.objects.filter(user=request.user).order_by('-created_at')
    paginator = Paginator(order_list, 10)  # Show 10 orders per page
    page_number = request.GET.get('page')
    orders = paginator.get_page(page_number)
    return render(request, 'users/order_history.html', {'orders': orders})

@login_required
def wishlist_view(request):
    wishlist = None
    if hasattr(request.user, 'wishlist'):
        wishlist = request.user.wishlist.products.select_related('category').prefetch_related('images', 'variants').all()
    return render(request, 'users/wishlist.html', {'wishlist': wishlist})

@login_required
def wishlist_add_view(request):
	if request.method == 'POST':
		product_id = request.POST.get('product_id')
		product = get_object_or_404(Product, id=product_id)
		wishlist, created = Wishlist.objects.get_or_create(user=request.user)
		wishlist.products.add(product)
		# Track wishlist add activity
		user = request.user
		if user.is_authenticated:
			try:
				from users.models_activity import Activity
				Activity.objects.create(
					user=user, activity_type='wishlist_add',
					product=product, store=product.store,
				)
			except Exception:
				pass
		
		success_message = f"'{product.name}' saved to wishlist."
		messages.success(request, success_message)
		
		# Return JSON for AJAX requests
		if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
			from django.http import JsonResponse
			return JsonResponse({'success': True, 'message': success_message})
		
		return redirect(request.META.get('HTTP_REFERER', 'products:shop'))
	return redirect('products:shop')

@login_required
def wishlist_remove_view(request):
    if request.method == 'POST':
        product_id = request.POST.get('product_id')
        product = get_object_or_404(Product, id=product_id)
        wishlist, created = Wishlist.objects.get_or_create(user=request.user)
        wishlist.products.remove(product)
        
        info_message = f"'{product.name}' removed from wishlist."
        messages.info(request, info_message)
        
        # Return JSON for AJAX requests
        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            from django.http import JsonResponse
            return JsonResponse({'success': True, 'message': info_message})
        
        return redirect(request.META.get('HTTP_REFERER', 'users:wishlist'))
    return redirect('users:wishlist')

from django.http import HttpResponse
from django.contrib.auth.views import LoginView, LogoutView
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth import login
from django.contrib import messages
from core.models import ChatConversation

@login_required
def chat_history(request):
    conversations = ChatConversation.objects.filter(
        Q(user=request.user) | Q(user__isnull=True, session_key=request.session.session_key)
    ).order_by('-updated_at')
    return render(request, 'users/chat_history.html', {
        'conversations': conversations,
    })

@login_required
def chat_conversation_detail(request, conv_id):
    conv = get_object_or_404(
        ChatConversation,
        pk=conv_id,
        user=request.user
    )
    return render(request, 'users/chat_conversation_detail.html', {
        'conversation': conv,
    })

def test_users(request):
	return HttpResponse('Users app is working!')

from .forms import EmailOrUsernameAuthenticationForm
from django.views.decorators.http import require_GET
from django.conf import settings as django_settings
import logging

logger = logging.getLogger(__name__)


@require_GET
def resolve_bank_account(request):
    """Resolve an account holder name from account number + bank code (Paystack).

    Read-only lookup only. Never creates a Paystack subaccount.
    Rate-limited per IP/user to protect Paystack API quota without breaking signup.
    """
    from django.core.cache import cache
    client_ip = (request.META.get('HTTP_X_FORWARDED_FOR') or '').split(',')[0].strip() or request.META.get('REMOTE_ADDR') or 'unknown'
    rl_actor = f'u:{request.user.pk}' if request.user.is_authenticated else f'ip:{client_ip}'
    rl_key = f'resolve_bank_rl:{rl_actor}'
    attempts = cache.get(rl_key, 0)
    if attempts >= 20:
        return JsonResponse({'ok': False, 'error': 'Too many lookup attempts. Please wait a few minutes and try again.'}, status=429)
    cache.set(rl_key, attempts + 1, 600)

    account_number = (request.GET.get('account_number') or '').strip()
    bank_code = (request.GET.get('bank_code') or '').strip()
    if len(account_number) != 10 or not account_number.isdigit():
        return JsonResponse({'ok': False, 'error': 'Enter a valid 10-digit account number.'}, status=400)
    if not bank_code:
        return JsonResponse({'ok': False, 'error': 'Select a bank first.'}, status=400)
    try:
        from paystack.client import PaystackClient
        from paystack.errors import ConfigurationError, TransportError
        secret = (getattr(django_settings, 'PAYSTACK_SECRET_KEY', None) or getattr(django_settings, 'PAYSTACK_SECRET', None) or '').strip()
        client = PaystackClient(secret_key=secret)
        try:
            ok, account_name, reason = client.verify_bank_account(account_number, bank_code)
        except TransportError:
            # A brief network failure should not leave the resolver stuck on a
            # stale result. Retry once, while still keeping the lookup optional.
            ok, account_name, reason = client.verify_bank_account(account_number, bank_code)
    except ConfigurationError:
        return JsonResponse({
            'ok': False,
            'error': 'Bank verification is not configured right now. Enter the account holder name manually.',
        }, status=200)
    except Exception as exc:
        logger.warning(
            'resolve_bank_account exception bank_code=%s account_number=****%s: %s',
            bank_code,
            account_number[-4:] if len(account_number) >= 4 else '****',
            exc,
            exc_info=True,
        )
        return JsonResponse({'ok': False, 'error': 'Paystack could not verify this account right now. Check the bank and account number, or enter the account holder name manually.'}, status=200)
    if not ok:
        logger.info(
            'resolve_bank_account failed bank_code=%s account_number=****%s reason=%s',
            bank_code,
            account_number[-4:] if len(account_number) >= 4 else '****',
            (reason or '').strip(),
        )
        msg = (reason or '').strip()
        if '404' in msg or 'not found' in msg.lower():
            msg = 'Could not confirm this account. Check that the bank and 10-digit account number are correct, then enter the name manually.'
        return JsonResponse({'ok': False, 'error': msg or 'Could not confirm this account. Check the bank and account number, then enter the name manually.'}, status=200)
    logger.info(
        'resolve_bank_account ok bank_code=%s account_number=****%s',
        bank_code,
        account_number[-4:] if len(account_number) >= 4 else '****',
    )
    return JsonResponse({'ok': True, 'account_name': account_name})


class UserLoginView(LoginView):
	template_name = 'users/login.html'
	authentication_form = EmailOrUsernameAuthenticationForm

	def get_context_data(self, **kwargs):
		context = super().get_context_data(**kwargs)
		from core.models import SiteContent
		banner = SiteContent.objects.filter(key='homepage_banner').first()
		context['banner_background_video'] = banner.background_video if banner else None
		return context

	def form_valid(self, form):
		response = super().form_valid(form)
		try:
			from django.shortcuts import redirect as _redirect
			from stores.models import Store, StoreMembership, StoreStatus
			from stores.payouts import ensure_owner_membership
			# Repair memberships for shops created before pending shops were
			# allowed into the vendor dashboard. This also makes the chooser
			# reliable for existing accounts with an orphaned second shop.
			for owned_store in Store.objects.filter(owner=self.request.user):
				ensure_owner_membership(owned_store)
			if StoreMembership.objects.filter(user=self.request.user).count() > 1:
				# Multiple shops: let the vendor choose which one to enter first.
				return _redirect('stores_vendor:chooser')
			draft = Store.objects.filter(owner=self.request.user, status=StoreStatus.DRAFT).order_by('-created_at').first()
			if draft:
				self.request.session['show_draft_vendor_popup'] = draft.name
		except Exception:
			pass
		return response

class UserLogoutView(LogoutView):
	template_name = 'users/logout.html'

def signup(request):
	from .forms import CustomUserCreationForm
	if request.method == 'POST':
		form = CustomUserCreationForm(request.POST)
		if form.is_valid():
			user = form.save()
			# Login with explicit backend (required when multiple backends are configured)
			login(request, user, backend='django.contrib.auth.backends.ModelBackend')
			return redirect('core:home')
	else:
		form = CustomUserCreationForm()
	return render(request, 'users/signup.html', {'form': form})

from django.contrib.auth.views import PasswordChangeView
from django.urls import reverse_lazy

class CustomPasswordChangeView(PasswordChangeView):
	template_name = 'users/change_password.html'
	success_url = reverse_lazy('users:profile')

	def form_valid(self, form):
		messages.success(self.request, 'Your password has been updated successfully!')
		return super().form_valid(form)


@login_required
def addresses_view(request):
	from .models import Address
	from .forms import AddressForm
	addresses = Address.objects.filter(user=request.user).order_by('-is_default', 'id')
	if request.method == 'POST':
		form = AddressForm(request.POST)
		if form.is_valid():
			address = form.save(commit=False)
			address.user = request.user
			# If this is set as default, unset all others first
			if address.is_default:
				Address.objects.filter(user=request.user).update(is_default=False)
			# If this is the first address, auto-set as default
			elif not addresses.exists():
				address.is_default = True
			address.save()
			messages.success(request, 'Address added successfully!')
			return redirect('users:addresses')
	else:
		form = AddressForm()
	return render(request, 'users/addresses.html', {'addresses': addresses, 'form': form})


@login_required
def address_edit_view(request, pk):
	from .models import Address
	from .forms import AddressForm
	address = get_object_or_404(Address, pk=pk, user=request.user)
	if request.method == 'POST':
		form = AddressForm(request.POST, instance=address)
		if form.is_valid():
			updated = form.save(commit=False)
			if updated.is_default:
				Address.objects.filter(user=request.user).exclude(pk=pk).update(is_default=False)
			updated.save()
			messages.success(request, 'Address updated successfully!')
			return redirect('users:addresses')
	else:
		form = AddressForm(instance=address)
	return render(request, 'users/addresses.html', {
		'addresses': Address.objects.filter(user=request.user).order_by('-is_default', 'id'),
		'form': form,
		'editing': address,
	})


@login_required
def address_delete_view(request, pk):
	from .models import Address
	address = get_object_or_404(Address, pk=pk, user=request.user)
	if request.method == 'POST':
		was_default = address.is_default
		address.delete()
		# Promote the first remaining address to default
		if was_default:
			first = Address.objects.filter(user=request.user).first()
			if first:
				first.is_default = True
				first.save()
		messages.success(request, 'Address removed.')
	return redirect('users:addresses')
