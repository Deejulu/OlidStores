"""The vendor dashboard. Read-only in this step; write paths come later.

Every view here is @vendor_scope'd, so `request.store` is resolved from the
signed-in user's membership and never from a URL parameter. The four-actor
matrix already proves the scoping holds; these tests prove the numbers are right
and that the settlement status is described honestly.
"""

from decimal import Decimal
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Avg, Count, F, Max, OuterRef, Q, Subquery, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.db import transaction
from django.views.decorators.http import require_POST

from orders.models import Order, OrderItem

from products.models import Category, Product

from .ledger import (
	EARNING_STATUSES,
	ledger_for,
	ledger_lines_for_store,
	store_earning_orders,
)
from .models import Store, StoreMembership, StoreStatus
from .scopes import (
	VendorModeOff,
	VendorScopeError,
	vendor_mode_enabled,
	vendor_scope,
	vendor_store_for,
)



def vendor_only(view_func):
	"""Landing page for an unauthenticated caller; vendors hit @vendor_scope."""
	def wrapper(request, *args, **kwargs):
		if not request.user.is_authenticated:
			return view_func(request, *args, **kwargs)
		return view_func(request, *args, **kwargs)
	wrapper.__name__ = view_func.__name__
	wrapper.__doc__ = view_func.__doc__
	return wrapper


@login_required
def shop_chooser(request):
	"""Pick which of the signed-in vendor's shops to enter.

	After login a vendor with more than one shop is sent here first so they
	choose the shop to work in, instead of being dropped into an arbitrary
	single shop. Each entry links to that shop's dashboard (?store=<id>).
	"""
	shops = (
		StoreMembership.objects
		.filter(user=request.user)
		.select_related('store')
		.order_by('store__created_at')
	)
	if not shops.exists():
		messages.info(request, 'You do not have a shop yet.')
		return redirect('users:profile')
	if shops.count() == 1:
		return redirect('stores_vendor:home')
	return render(request, 'stores/vendor/shop_chooser.html', {'shops': shops})


def vendor_home(request):
	"""Landing page: the five analytics numbers, nothing more.

	The one vendor view that does NOT simply 404 an admin with no membership.
	A superuser is very often a vendor too - David owns the platform's own shop
	- but a superuser account created for a test, or for an operator who only
	ever does oversight, has no shop. Sending that account to a dashboard of
	zeros reads as a broken page rather than as the truth, which is that there is
	nothing here yet. So the absence is explained.

	Every OTHER vendor view is untouched and still 404s for that account. This is
	not a loosening of vendor_scope: the mode flag and the membership test below
	are the same two primitives the decorator uses, and only the no-membership
	case is handled differently, on the landing page only.
	"""
	if not vendor_mode_enabled():
		raise VendorModeOff('Vendor features are not enabled.')

	# Optional: open a specific one of the vendor's shops (from the chooser).
	# A shop the user is not a member of is ignored and falls back to their shop.
	requested_store_id = request.GET.get('store') or request.GET.get('store_id')
	try:
		requested_store_id = int(requested_store_id) if requested_store_id else None
	except (TypeError, ValueError):
		requested_store_id = None
	store = vendor_store_for(request.user, requested_store_id)
	if store is None:
		if not request.user.is_superuser:
			# Not a vendor and not an operator: this is not their page, and a 404
			# says no more than that.
			raise VendorScopeError('No vendor access to this store.')
		return render(request, 'stores/vendor/no_shop.html', {
			'platform_overview_url': reverse('stores_admin:admin_overview')
			if vendor_mode_enabled() else None,
		})

	request.store = store
	try:
		request.session['vendor_store_id'] = store.pk
	except Exception:
		pass
	# From here on this is the ordinary vendor dashboard, scoped to one store.
	#
	# If the shop is still a draft, raise the "complete your application" popup
	# here - on the dashboard, never on the post-signup credentials page - so
	# the two flows stay separate. The context processor consumes the flag once
	# and the modal's "Dismiss for now" lets the vendor ignore it for the session.
	if store.status == StoreStatus.DRAFT:
		# Show the "complete your application" prompt unless the vendor dismissed
		# it recently (keyed to this store). Dismissal is stored in the session
		# and lingers for 24 hours, or until the shop is no longer a draft, so
		# "Dismiss for now" actually sticks instead of reappearing on every
		# dashboard load.
		dismissed_at = request.session.get(f"draft_popup_dismissed_{store.pk}")
		recent = False
		if dismissed_at:
			try:
				recent = (timezone.now().timestamp() - float(dismissed_at)) < 24 * 3600
			except (TypeError, ValueError):
				recent = False
		if not recent:
			try:
				request.session["show_draft_vendor_popup"] = store.name
			except Exception:
				pass
		# Surface the admin's disapproval reason (if any) to the vendor.
		try:
			from stores.models import StoreStatusEvent
			latest = StoreStatusEvent.objects.filter(
				store=store, to_status=StoreStatus.DRAFT,
			).exclude(note='').order_by('-created_at').first()
			if latest is not None:
				request.session['draft_disapproval_reason'] = latest.note
			else:
				request.session.pop('draft_disapproval_reason', None)
		except Exception:
			pass
	#
	# No figures are computed here. This page used to build a strip of numbers
	# at the top, which meant two things: the dashboard looked nothing like the
	# admin's, and the analytics lived above the tools that change them. Both
	# were wrong, so the numbers moved to the Analytics screen - the same view
	# and template the admin uses, pinned to this shop - and this page is now
	# the card grid and nothing else.
	from .dashboard_cards import build_cards

	summary = ledger_for(store)

	# Get the global homepage banner video for background
	from core.views import _get_sitecontent
	banner = _get_sitecontent('homepage_banner')
	banner_background_video = banner.background_video if banner else None

	return render(request, 'stores/vendor/home.html', {
		'store': store,
		'cards': build_cards('vendor', store),
		'entitlement': summary.as_dict(),
		'suspended': store.status == StoreStatus.SUSPENDED,
		'banner_background_video': banner_background_video,
	})


@require_POST
@login_required
def dismiss_draft_popup(request):
	"""Record that the vendor dismissed the draft-application prompt.

	Keyed to the caller's store so the dismissal only affects that shop, and
	lasts 24 hours (or until the shop is no longer a draft, in which case
	vendor_home stops raising the popup anyway).
	"""
	store = vendor_store_for(request.user)
	if store is None:
		return redirect("stores_vendor:home")
	request.session[f"draft_popup_dismissed_{store.pk}"] = timezone.now().timestamp()
	from django.utils.http import url_has_allowed_host_and_scheme
	next_url = request.POST.get("next") or ""
	if next_url and url_has_allowed_host_and_scheme(
		url=next_url,
		allowed_hosts={request.get_host()},
		require_https=request.is_secure(),
	):
		return redirect(next_url)
	return redirect("stores_vendor:home")


@vendor_scope()
def vendor_notifications(request):
	"""Vendor notifications inbox.

	Only store-scoped and user-specific notifications are shown. General
	broadcasts (user=None, store=None) are excluded so a vendor never sees
	announcements meant for other shops or the platform at large.
	"""
	store = request.store
	from users.models_notification import Notification
	from django.core.paginator import Paginator
	from django.db import models as _m

	qs = Notification.objects.filter(
		_m.Q(store=store) | _m.Q(user=request.user)
	).select_related('user', 'store').order_by('-created_at')

	paginator = Paginator(qs, 20)
	page_number = request.GET.get('page', 1)
	page_obj = paginator.get_page(page_number)

	unread_count = qs.filter(is_read=False).count()
	counts = {
		'order': qs.filter(notification_type='order', is_read=False).count(),
		'chat': qs.filter(notification_type='chat', is_read=False).count(),
		'vendor': qs.filter(notification_type='vendor', is_read=False).count(),
	}

	return render(request, 'stores/vendor/notifications.html', {
		'store': store,
		'unread_count': unread_count,
		'counts': counts,
		'notifications': page_obj,
		'page_obj': page_obj,
	})


@vendor_scope()
def vendor_products(request):
	"""The vendor's catalogue, rendered with the admin's own product screen.

	Same template, same layout, same columns, same buttons as
	/admin-dashboard/products/ - Edit, Delete and Pause included, because a
	seller owns their catalogue outright. Two things differ and only two:

	  * the shop is forced. There is no shop picker and no way to name another
	    shop in the URL, so the list and every bulk action below it can only
	    ever reach this vendor's own products;
	  * ``vendor_mode`` hides what is not a vendor's to run: the shop filter and
	    the bulk-add form, which creates products against a chosen category and
	    has no vendor equivalent.

	The bulk actions are handled here rather than by calling the admin view,
	which is @admin_role_required and would refuse a vendor outright. The scope
	comes first and every queryset below it is built from that one store, which
	is the same order the admin view applies them in.
	"""
	from django.db.models import Q

	store = request.store

	if request.method == 'POST' and 'bulk_action' in request.POST:
		action = request.POST.get('bulk_action')
		product_ids = request.POST.getlist('product_ids')
		# Scoped before anything is read from the selection, so a posted id
		# belonging to another shop is simply not found rather than acted on.
		selected = Product.objects.filter(id__in=product_ids, store=store)

		if action == 'delete':
			count = selected.count()
			selected.delete()
			messages.success(request, f'Successfully deleted {count} products.')
		elif action == 'activate':
			messages.success(request, f'Resumed {selected.update(is_editable=True)} products.')
		elif action == 'deactivate':
			messages.success(request, f'Paused {selected.update(is_editable=False)} products.')
		elif action in ('stock_zero', 'restock_default', 'restock_all_zero'):
			target = (
				Product.objects.filter(store=store, stock=0)
				if action == 'restock_all_zero' else selected
			)
			touched = 0
			for product in target:
				product.stock = 0 if action == 'stock_zero' else (
					(product.reorder_level * 2) if getattr(product, 'reorder_level', 0) else 20
				)
				product.save(update_fields=['stock'])
				touched += 1
			messages.success(request, f'Updated stock on {touched} products.')
		elif action in ('price_increase', 'price_decrease'):
			try:
				percentage = float(request.POST.get('price_percentage', 10))
				factor = 1 + (percentage / 100 if action == 'price_increase' else -percentage / 100)
				touched = 0
				for product in selected:
					product.price = product.price * factor
					product.save(update_fields=['price'])
					touched += 1
				messages.success(request, f'Repriced {touched} products.')
			except ValueError:
				messages.error(request, 'Invalid percentage value.')

		return redirect('stores_vendor:products')

	products = (
		Product.objects
		.filter(store=store)
		.select_related('category')
		.order_by('category__name', 'name')
	)

	search = (request.GET.get('search') or '').strip()
	if search:
		products = products.filter(
			Q(name__icontains=search) | Q(description__icontains=search)
			| Q(category__name__icontains=search)
		)

	categories = (
		Category.objects
		.filter(store=store)
		.order_by('name')
	)

	return render(request, 'admin_dashboard/products/product_list.html', {
		'products': products,
		'categories': categories,
		'search_query': search,
		'vendor_mode': True,
		# Their own shop, supplied as though it had been chosen in the filter.
		# The template uses this for the "these are your shop's products" notice
		# and to keep the shop value on the bulk-action form.
		'selected_store': store,
		'shops': [store],
		'store': store,
		'suspended': store.status == 'suspended',
	})
	category = request.GET.get('category') or ''
	if category:
		products = products.filter(category__slug=category)
	search = (request.GET.get('q') or '').strip()
	if search:
		products = products.filter(
			Q(name__icontains=search) | Q(description__icontains=search)
		)

	return render(request, 'stores/vendor/products.html', {
		'store': store,
		'products': products,
		'categories': store.categories.order_by('name'),
		'category': category,
		'search': search,
	})


@vendor_scope()
def vendor_orders(request):
	"""The vendor's orders, on the admin's own Orders Management screen.

	Same tiles, same status tabs, same search, same bulk actions as
	/admin-dashboard/orders/ - because a seller runs their own order book and
	should not be handed a lesser screen than an operator running the same shop.

	Two things make it theirs rather than the platform's:

	  * the shop is forced. It is passed into the shared context builder, so
	    every count on the page - the tiles, the tab numbers, "needs attention" -
	    is computed from this shop alone, and ?shop= in the URL is ignored
	    because a vendor has no second shop to name;
	  * ``vendor_mode`` hides the shop picker, which for one shop could only
	    ever say "All shops" and mean their own.

	The bulk actions below run against the same guards the admin's do: an order
	with a confirmed payment cannot be cancelled or deleted, and the selection
	is rebuilt from this shop before anything is written.
	"""
	from admin_dashboard.views import _get_order_list_context

	store = request.store

	if request.method == 'POST' and 'bulk_action' in request.POST:
		action = request.POST.get('bulk_action')
		order_ids = request.POST.getlist('order_ids')
		# Rebuilt from the store rather than trusted from the form, so a posted
		# id belonging to another shop is not found rather than acted on.
		selected = Order.objects.filter(id__in=order_ids, store=store)

		# An order that has been paid for is not the vendor's to cancel or
		# delete, exactly as on the admin's screen.
		paid = selected.filter(paymenttransaction__status='success').distinct()
		modifiable = selected.exclude(paymenttransaction__status='success')

		from django.utils import timezone as _tz

		if action == 'mark_processing':
			messages.success(request, f"Marked {selected.update(status='Processing')} orders as Processing.")
		elif action == 'mark_shipped':
			messages.success(request, f"Marked {selected.update(status='Shipped', shipped_at=_tz.now())} orders as Shipped.")
		elif action == 'mark_delivered':
			messages.success(request, f"Marked {selected.update(status='Delivered', delivered_at=_tz.now())} orders as Delivered.")
		elif action == 'mark_cancelled':
			protected = paid.count()
			messages.success(request, f"Cancelled {modifiable.update(status='Cancelled')} orders.")
			if protected:
				messages.warning(request, f'{protected} orders with confirmed payments cannot be cancelled.')
		elif action == 'delete':
			protected = paid.count()
			count = modifiable.count()
			for order in modifiable:
				order.soft_delete()
			messages.success(request, f'Deleted {count} orders.')
			if protected:
				messages.warning(request, f'{protected} orders with confirmed payments cannot be deleted.')

		return redirect('stores_vendor:orders')

	context = _get_order_list_context(request, store=store)
	# The builder runs the numbers off the forced store, but it still fills
	# selected_store/shops from ?shop=, which a vendor never sends. Overwritten
	# here so the template's own-shop notice and the SHOP_SLUG the bulk actions
	# carry both name this shop rather than nothing.
	context.update({
		'vendor_mode': True,
		'store': store,
		'selected_store': store,
		'shops': [store],
		'suspended': store.status == 'suspended',
	})
	return render(request, 'admin_dashboard/orders/order_list.html', context)


@vendor_scope()
def vendor_order_detail(request, order_id):
	"""One order. Scoped by store, so another vendor's order id is a 404."""
	store = request.store
	order = get_object_or_404(
		Order.objects.select_related('store').prefetch_related('items'),
		id=order_id,
		store=store,
	)
	return render(request, 'stores/vendor/order_detail.html', {
		'store': store,
		'order': order,
		'order_group': getattr(order, 'order_group', None),
		# Which transitions this order may legally make right now. The template
		# offers exactly these and nothing else, so the panel cannot offer a
		# move the view would refuse.
		'can_start_processing': order.status == 'Pending',
		'can_ship': order.status == 'Processing',
		'can_retag': order.status == 'Shipped',
		'can_deliver': order.status == 'Shipped',
	})


@vendor_scope()
def vendor_customers(request):
	"""Who bought from THIS shop.

	The rule this screen exists to enforce, stated once so it is testable:

	  * A vendor MAY see a customer's contact details IF that customer bought
	    from this shop. The order is the commercial relationship, and the details
	    on it are the ones the customer gave for that purchase.

	  * A vendor MAY NOT see any other customer. The set is built from this
	    shop's orders, never from the user table, so a platform customer who
	    has never ordered here is not merely hidden behind a filter - they are
	    not in the query at all.

	  * A vendor MAY NOT see a customer's platform-wide spend. Every number
	    here is a sum over this shop's orders only, so a customer who spends
	    a great deal elsewhere cannot be profiled through it.

	Contact details are read off the most recent order rather than off the
	account, for the same reason the activity panel uses the name on the ORDER:
	the vendor's relationship is with the purchase, not the account.

	The order detail page still withholds the email address. A list of people is
	the place a vendor needs to reach their customers; an individual order is
	the place it needs a delivery address, and showing the whole order history's
	worth of email addresses one page at a time is a leak with no use.
	"""
	store = request.store

	# Account holders. Grouped by user over this shop's orders only, so the
	# rows that exist are exactly the customers this shop has sold to.
	latest_for_customer = Order.objects.filter(
		store=store,
		user_id=OuterRef('user_id'),
	).order_by('-created_at', '-id')
	account_customers = (
		Order.objects
		.filter(store=store, user__isnull=False)
		.values('user_id')
		.annotate(
			order_count=Count('id'),
			spend=Sum('total'),
			last_order_at=Max('created_at'),
			name=Subquery(latest_for_customer.values('full_name')[:1]),
			email=Subquery(latest_for_customer.values('email')[:1]),
			phone=Subquery(latest_for_customer.values('phone')[:1]),
		)
		.order_by('-spend', '-last_order_at')
	)

	# Guest checkouts: no account, but still a real buyer who gave this shop a
	# name, a phone number and an address. Grouped by the email on the order,
	# which is the only identifier two guest orders reliably share.
	guest_customers = (
		Order.objects
		.filter(store=store, user__isnull=True)
		.exclude(email='')
		.values('email')
		.annotate(
			order_count=Count('id'),
			spend=Sum('total'),
			last_order_at=Max('created_at'),
			name=Subquery(
				Order.objects
				.filter(store=store, user__isnull=True, email=OuterRef('email'))
				.order_by('-created_at', '-id')
				.values('full_name')[:1]
			),
			phone=Subquery(
				Order.objects
				.filter(store=store, user__isnull=True, email=OuterRef('email'))
				.order_by('-created_at', '-id')
				.values('phone')[:1]
			),
		)
		.order_by('-spend', '-last_order_at')
	)

	search = (request.GET.get('q') or '').strip()
	if search:
		account_customers = account_customers.filter(
			Q(name__icontains=search) | Q(email__icontains=search)
		)
		guest_customers = guest_customers.filter(
			Q(name__icontains=search) | Q(email__icontains=search)
		)

	customers = [
		{
			'name': row['name'] or '(no name on order)',
			'email': row['email'] or '',
			'phone': row['phone'] or '',
			'order_count': row['order_count'],
			'spend': row['spend'] or Decimal('0.00'),
			'last_order_at': row['last_order_at'],
			'has_account': True,
		}
		for row in account_customers[:200]
	]
	customers += [
		{
			'name': row['name'] or '(no name on order)',
			'email': row['email'] or '',
			'phone': row['phone'] or '',
			'order_count': row['order_count'],
			'spend': row['spend'] or Decimal('0.00'),
			'last_order_at': row['last_order_at'],
			'has_account': False,
		}
		for row in guest_customers[:200]
	]
	customers.sort(key=lambda c: (c['last_order_at'], c['spend']), reverse=True)

	# The admin's own Customers screen, fed with the accounts that bought from
	# THIS shop. Derived from this shop's orders rather than from the user
	# table, so a platform account that never bought here is not on this page.
	#
	# Guest checkouts have no user row, so they cannot appear in a list of
	# accounts; they remain visible on the Orders screen, and the count is
	# stated on the page rather than silently dropped.
	#
	# BEHAVIOUR CHANGE, deliberate: this screen used to be its own template that
	# read contact details off the most recent ORDER, and it now shares the
	# admin's account-based screen. Who can be SEEN is unchanged - still only
	# customers who bought from this shop. What is shown for each one is now
	# the contact on their account rather than the contact on the order they
	# placed here, because that is what the shared template renders. The
	# scoping rules above still hold; the order detail page still withholds the
	# email address.
	from django.contrib.auth import get_user_model

	User = get_user_model()
	users = User.objects.filter(
		order__in=Order.objects.filter(store=store)
	).distinct().order_by('-date_joined')

	search = (request.GET.get('search') or '').strip()
	if search:
		users = users.filter(
			Q(username__icontains=search) | Q(email__icontains=search)
			| Q(first_name__icontains=search) | Q(last_name__icontains=search)
		)

	guest_total = len(guest_customers)

	return render(request, 'admin_dashboard/customers/customer_list.html', {
		'users': users,
		'search_query': search,
		# Read by the template: hides the bulk activate/deactivate/delete form,
		# which acts on platform accounts and must never be reachable from a
		# vendor's screen.
		'vendor_mode': True,
		'store': store,
		'scope_note': (
			'Accounts that have ordered from %s. Guest checkouts, which have no '
			'account, are not listed here - see Orders. Nothing on this page '
			'describes these customers anywhere except this shop.'
			% store.name
		) + (' %d guest checkout(s) are not shown.' % guest_total if guest_total else ''),
	})


@vendor_scope()
@require_POST
def vendor_ship_order(request, order_id):
	"""Mark one of this shop's processing orders as shipped.

	While the order is already Shipped the same form only corrects the tracking
	number, because a mistyped number is the common case and a vendor should not
	have to un-ship an order to fix it.
	"""
	store = request.store
	tracking_number = (request.POST.get('tracking_number') or '').strip()
	if len(tracking_number) > 100:
		messages.error(request, 'Tracking numbers must be 100 characters or fewer.')
		return redirect('stores_vendor:order_detail', order_id=order_id)

	with transaction.atomic():
		order = get_object_or_404(
			Order.objects.select_for_update(),
			id=order_id,
			store=store,
		)
		if order.status == 'Shipped':
			order.tracking_number = tracking_number
			order.save(update_fields=['tracking_number', 'updated_at'])
			messages.success(request, f'Tracking number updated for {order.number}.')
			return redirect('stores_vendor:order_detail', order_id=order.id)

		if order.status != 'Processing':
			messages.error(
				request,
				'Only processing orders can be marked as shipped.',
			)
			return redirect('stores_vendor:order_detail', order_id=order.id)

		order.status = 'Shipped'
		order.shipped_at = timezone.now()
		order.tracking_number = tracking_number
		order.save(update_fields=[
			'status', 'shipped_at', 'tracking_number', 'updated_at',
		])

	messages.success(request, f'Order {order.number} marked as shipped.')
	return redirect('stores_vendor:order_detail', order_id=order.id)


@vendor_scope()
@require_POST
def vendor_process_order(request, order_id):
	"""Accept a pending order into fulfilment.

	The first half of the chain a vendor needs to run a shop unaided. There is no
	vendor cancel: cancelling changes who owes money, and that stays an admin
	decision.
	"""
	store = request.store
	with transaction.atomic():
		order = get_object_or_404(
			Order.objects.select_for_update(),
			id=order_id,
			store=store,
		)
		if order.status != 'Pending':
			messages.error(
				request,
				'Only pending orders can be moved into processing.',
			)
			return redirect('stores_vendor:order_detail', order_id=order.id)

		# save(), not .update(): the status-change signal notifies the customer
		# and, for a manual bank transfer, takes the reserved stock. A bulk
		# queryset update would skip both and leave a customer who paid waiting.
		order.status = 'Processing'
		order.save(update_fields=['status', 'updated_at'])

	messages.success(request, f'Order {order.number} is now being processed.')
	return redirect('stores_vendor:order_detail', order_id=order.id)


@vendor_scope()
@require_POST
def vendor_deliver_order(request, order_id):
	"""Close out a shipped order as delivered."""
	store = request.store
	with transaction.atomic():
		order = get_object_or_404(
			Order.objects.select_for_update(),
			id=order_id,
			store=store,
		)
		if order.status != 'Shipped':
			messages.error(
				request,
				'Only shipped orders can be marked as delivered.',
			)
			return redirect('stores_vendor:order_detail', order_id=order.id)

		order.status = 'Delivered'
		order.delivered_at = timezone.now()
		order.save(update_fields=['status', 'delivered_at', 'updated_at'])

	messages.success(request, f'Order {order.number} marked as delivered.')
	return redirect('stores_vendor:order_detail', order_id=order.id)


@vendor_scope()
def vendor_analytics(request):
	"""The vendor's analytics, on the admin's own analytics screen.

	The dashboard's Analytics card used to scroll back up to a strip of four
	numbers on the dashboard itself, because there was no vendor analytics page
	to send anyone to. This is that page: the same view, the same template and
	the same figures as the admin's per-shop report, with the shop pinned to the
	one this account owns.

	The shop comes from ``vendor_scope``, which resolves it from membership, so
	there is no slug on the URL to edit and no second shop to reach.
	"""
	from admin_dashboard.views import analytics_for_store

	return analytics_for_store(request, request.store)


@vendor_scope()
def vendor_activity(request):
	"""What customers did in this shop.

	A deliberate split of the same data by relationship, because a view and a
	purchase are not the same thing:

	  * ORDERS are named. Someone who bought from this shop has a commercial
	    relationship with it, and their name is already on the order.

	  * VIEWS, CART ADDS and WISHLIST ADDS are anonymous. Someone who only
	    looked at a product has not bought anything, so their identity is not
	    this shop's to display - and "customers who didn't buy" is precisely
	    what the isolation rule says a vendor may not see. They are aggregated
	    per product instead, which is what a shop owner actually needs from
	    them: which products get attention.
	"""
	store = request.store
	from users.models_activity import Activity

	cutoff = timezone.now() - timedelta(days=7)
	activity = (
		Activity.objects
		.filter(store=store)
		.select_related('user', 'product')
	)

	summary = {
		'views': activity.filter(activity_type='view').count(),
		'cart_adds': activity.filter(activity_type='cart_add').count(),
		'wishlist_adds': activity.filter(activity_type='wishlist_add').count(),
		'orders': activity.filter(activity_type='order').count(),
		'views_7d': activity.filter(activity_type='view', timestamp__gte=cutoff).count(),
		'buyers_7d': activity.filter(activity_type='order', timestamp__gte=cutoff).count(),
	}

	# Interest signals, aggregated per product. No customer is identified here.
	interest = (
		activity
		.exclude(activity_type='order')
		.exclude(product__isnull=True)
		.values('product_id', 'product__name')
		.annotate(
			views=Count('id', filter=Q(activity_type='view')),
			cart_adds=Count('id', filter=Q(activity_type='cart_add')),
			wishlist_adds=Count('id', filter=Q(activity_type='wishlist_add')),
		)
		.order_by('-views', '-cart_adds')
		[:25]
	)
	interest = [
		{
			'product': row['product__name'],
			'views': row['views'],
			'cart_adds': row['cart_adds'],
			'wishlist_adds': row['wishlist_adds'],
			'total': row['views'] + row['cart_adds'] + row['wishlist_adds'],
		}
		for row in interest
	]

	# Buyers. Named, because they bought.
	buyers = []
	for row in activity.filter(activity_type='order').select_related('user')[:50]:
		order = Order.objects.filter(pk=row.order_id).first() if row.order_id else None
		buyers.append({
			'when': row.timestamp,
			'order_id': order.id if order else None,
			# The name on the ORDER, not the account username: the vendor has a
			# commercial relationship with the buyer, not with the account.
			'customer': order.full_name if order else row.user.get_username(),
			'order_number': order.number if order else None,
			'amount': order.total if order else None,
		})

	return render(request, 'stores/vendor/activity.html', {
		'store': store,
		'summary': summary,
		'interest': interest,
		'buyers': buyers,
		'anonymous_interest': True,
		'read_only': True,
	})


@vendor_scope()
def vendor_payments(request):
	"""The vendor's payments, on the admin's own Paystack dashboard.

	Same tiles - total transactions, successful, failed, total amount, last 24
	hours, unreconciled - same search, same status and date filters, same table
	and Export, because a seller reconciling their own takings should not be
	handed a lesser screen than an operator reconciling the same shop.

	The shop is forced into the shared context builder, so every figure is this
	shop's and the URL cannot name another. What you are owed is a different
	question from what Paystack moved, so it keeps its own page at
	/vendor/payments/ledger/ rather than being folded in here.
	"""
	from admin_dashboard.views import _payments_context

	store = request.store
	context = _payments_context(request, store=store)
	context.update({
		'vendor_mode': True,
		'store': store,
		'selected_store': store,
	})
	return render(request, 'admin_dashboard/payments/payments_dashboard.html', context)


@vendor_scope()
def vendor_payments_ledger(request):
	"""The four ledger numbers, plus settlement described honestly.

	Settlement status here is the PLATFORM's record, not a mirror of what Paystack
	credited. Under split rails the money moves to the vendor automatically and
	the platform has no observation of it, so claiming a settlement state it
	cannot know would be inventing data the vendor then relies on.
	"""
	store = request.store
	commission = 0 if request.user.is_superuser else None
	summary = ledger_for(store, commission_rate=commission)

	return render(request, 'stores/vendor/payments.html', {
		'store': store,
		'entitlement': summary.as_dict(),
		'lines': ledger_lines_for_store(store, limit=200),
		'order_count': store.orders.count(),
		'settlement_basis': (
			'platform_record',
		),
'settlement_note': (
            'Your share settles to your registered bank account automatically '
            'through Paystack. This figure is the platform\'s record of what it '
            'believes you are owed; it is not a bank statement and not a '
            'confirmation that a transfer has landed.'
        ),
        'read_only': True,
    })


@vendor_scope()
def vendor_content_management(request):
	"""
	The vendor's content management hub.

	Three things a shop owner changes about their own shop, in the one place:
	the shop's name and contact details, its accent colour, and its delivery
	settings. Anything that belongs to the whole platform - the curated lists
	of cities and towns every customer picks from - is deliberately absent,
	because a vendor editing that would reprice every other shop's customers.

	Read-only summary: this page links out, it does not duplicate the forms.
	"""
	from delivery.models import StoreDeliverySettings, StoreDeliveryState

	settings_obj = StoreDeliverySettings.for_store(
		request.store, _skip_recalc=True
	)
	wanted_states = set(
		StoreDeliveryState.objects.filter(
			store=request.store, is_active=True
		).values_list('name', flat=True)
	)

	return render(request, 'stores/vendor/content_management.html', {
		'store': request.store,
		'delivery_settings': settings_obj,
		'theme_color': request.store.theme_color or '',
		# Only this shop's states, not the platform's. A vendor sees the list
		# they chose, not the one everybody else gets.
		'active_state_count': len(wanted_states),
		'wanted_states': sorted(wanted_states),
	})


@vendor_scope()
def vendor_delivery_settings(request):
	import logging
	logging.getLogger(__name__).info('vendor_delivery_settings: method=%s user=%s path=%s', request.method, getattr(request.user,'username',None), request.path)
	"""Where a vendor sets their shop's delivery location and pricing.

	This is the vendor-side mirror of the platform's own delivery pricing
	screen. The two share one rule: the shop's base location is where every
	distance is measured from, and the base price is what a Small item costs
	there. Everything else - the distance bands, the size multipliers, the
	rounding - is derived, so the vendor only ever sets those four things and
	the price a customer pays follows from where they live and how big their
	order is.

	The shop is forced by @vendor_scope, so a vendor cannot name another shop
	in the URL and cannot edit anyone else's pricing.
	"""
	from delivery.data_nigeria import NIGERIA_STATES
	from delivery.distance import base_location_label, reassign_bands_from_base, resolve_base_coordinates
	from delivery.models import (
		DeliveryLocation,
		DeliveryState,
		StoreDeliveryState,
		StoreDeliveryBand,
		StoreDeliverySettings,
		StoreTownDelivery,
		Town,
	)

	settings_obj = StoreDeliverySettings.for_store(request.store)
	recalc = False
	location_saved = False

	if request.method == 'POST':
		import logging
		_log = logging.getLogger(__name__)
		_log.info('delivery_settings POST: keys=%s user=%s', list(request.POST.keys())[:10], getattr(request.user, 'username', None))
		if 'save_delivery_states' in request.POST:
			wanted = set(request.POST.getlist('delivery_states'))
			StoreDeliveryState.objects.filter(store=settings_obj.store).delete()
			for state_name in wanted:
				StoreDeliveryState.objects.create(
					store=settings_obj.store,
					name=state_name,
					is_active=True,
				)
			_log.info('delivery_settings: saved additional delivery states for store=%s', settings_obj.store_id)
			messages.success(request, 'Saved. Your additional delivery states are updated.')
			target_url = reverse('stores_vendor:delivery_settings')
			if request.POST.get('next') == 'application':
				target_url += '?next=application'
			return redirect(target_url)

		if 'save_delivery_towns' in request.POST:
			coverage_states = set(
				StoreDeliveryState.objects.filter(
					store=settings_obj.store, is_active=True,
				).values_list('name', flat=True)
			)
			coverage_states.add(settings_obj.base_state)

			# Check if town catalog is sufficiently populated (needs ~5000+ towns
			# for full Nigeria coverage). If not, the background seed may still
			# be running; reject the save to avoid silently dropping selections.
			from django.core.cache import cache
			town_catalog_count = cache.get('town_catalog_count')
			if town_catalog_count is None:
				town_catalog_count = Town.objects.filter(is_active=True).count()
				cache.set('town_catalog_count', town_catalog_count, 300)
			if town_catalog_count < 5000:
				messages.error(
					request,
					f'Cannot save: town catalog is still loading ({town_catalog_count:,} towns). '
					f'Please wait a moment and try again.'
				)
				return redirect('stores_vendor:delivery_settings')

			wanted_ids = set(request.POST.getlist('delivery_towns'))
			_log.info('delivery_settings: wanted_ids=%d', len(wanted_ids))
			_log.info('delivery_settings: querying allowed towns')
			allowed = Town.objects.filter(
				pk__in=wanted_ids,
				city__state__in=coverage_states,
				is_active=True,
				is_reviewed=True,
				needs_decision=False,
			).select_related('city', 'lga')

			# An additional state is not valid coverage by itself. The vendor must
			# choose at least one town (or use the entire-LGA/state controls, which
			# submit that LGA's towns) before the state can remain deliverable.
			selected_states = {
				name.strip().lower()
				for name in allowed.values_list('city__state', flat=True)
			}
			missing_states = sorted(
				name for name in coverage_states
				if name.strip().lower() != (settings_obj.base_state or '').strip().lower()
				and name.strip().lower() not in selected_states
			)
			_log.info('delivery_settings: missing_states=%s', missing_states)
			if missing_states:
				messages.error(
					request,
					'Choose at least one town or LGA in each additional state before saving: '
					f'{", ".join(missing_states)}.',
				)
				return redirect('stores_vendor:delivery_settings')

			if wanted_ids and not allowed.exists():
				messages.error(
					request,
					'No towns could be saved. The town catalog may still be seeding — please wait a moment and try again.',
				)
				return redirect('stores_vendor:delivery_settings')

			# Replace coverage in one pass: wipe this store's town rows and
			# recreate from the allowed set. This avoids huge NOT-IN lists and
			# per-row updates that made large selections (entire states) hang.
			_log.info('delivery_settings: deleting existing town rows')
			StoreTownDelivery.objects.filter(store=settings_obj.store).delete()
			_log.info('delivery_settings: delete done')
			_log.info('delivery_settings: bulk_create start (allowed=%d)', allowed.count())
			# Use raw SQL multi-row INSERT instead of ORM bulk_create: Django's
			# bulk_create of 6000+ rows hangs on Render/Postgres (11s+ with no
			# completion). A single multi-row INSERT is orders of magnitude
			# faster and avoids ORM overhead.
			from django.db import connection
			from django.utils import timezone
			now = timezone.now()
			store_id = settings_obj.store_id
			rows = [(store_id, town.id, True, now) for town in allowed]
			_log.info('delivery_settings: raw insert start (rows=%d)', len(rows))
			with connection.cursor() as cur:
				# Chunk to keep SQL statement size reasonable.
				chunk = 1000
				for i in range(0, len(rows), chunk):
					batch = rows[i:i+chunk]
					placeholders = ','.join(['(%s,%s,%s,%s)'] * len(batch))
					params = [v for r in batch for v in r]
					cur.execute(
						'INSERT INTO delivery_storetowndelivery (store_id, town_id, is_active, created_at) VALUES '
						+ placeholders,
						params,
					)
					_log.info('delivery_settings: inserted batch %d/%d', i//chunk + 1, (len(rows)+chunk-1)//chunk)
			_log.info('delivery_settings: raw insert done')

			# When every rendered town in a coverage state is selected, treat
			# that state as covered at state level too (used by checkout).
			from collections import defaultdict
			state_town_ids = defaultdict(set)
			for town in allowed:
				state_town_ids[town.city.state].add(town.id)
			# Prefetch all state town id sets in one query.
			state_pk_map = defaultdict(set)
			for tid, st in Town.objects.filter(
				city__state__in=list(coverage_states),
				is_active=True,
				is_reviewed=True,
				needs_decision=False,
			).values_list('id', 'city__state'):
				state_pk_map[st].add(tid)
			for state_name in list(coverage_states):
				state_town_pks = state_pk_map.get(state_name, set())
				submitted = state_town_ids.get(state_name, set())
				if state_town_pks and state_town_pks == submitted:
					StoreDeliveryState.objects.get_or_create(
						store=settings_obj.store, name=state_name,
						defaults={'is_active': True},
					)

			_log.info('delivery_settings: saved covered towns (allowed=%d) for store=%s', allowed.count() if hasattr(allowed,'count') else len(list(allowed)), settings_obj.store_id)
			_log.info('delivery_settings: raw insert done, success')
			messages.success(request, 'Saved. Your covered towns are updated.')
			_url = reverse('stores_vendor:delivery_settings')
			if request.POST.get('next') == 'application':
				_url += '?next=application'
			return redirect(_url)

		base_state = (request.POST.get('base_state') or '').strip()
		base_lga = (request.POST.get('base_lga') or '').strip()
		base_city = (request.POST.get('base_city') or '').strip()
		theme_color = (request.POST.get('theme_color') or '').strip()
		base_price_raw = (request.POST.get('base_price') or '').strip()
		base_price_medium_raw = (request.POST.get('base_price_medium') or '').strip()
		base_price_large_raw = (request.POST.get('base_price_large') or '').strip()
		try:
			base_price = Decimal(base_price_raw or '0')
		except (InvalidOperation, TypeError):
			base_price = settings_obj.base_price
		try:
			base_price_medium = Decimal(base_price_medium_raw) if base_price_medium_raw else None
		except (InvalidOperation, TypeError):
			base_price_medium = settings_obj.base_price_medium
		try:
			base_price_large = Decimal(base_price_large_raw) if base_price_large_raw else None
		except (InvalidOperation, TypeError):
			base_price_large = settings_obj.base_price_large
		try:
			rounding = Decimal(request.POST.get('rounding_step') or '50')
		except (InvalidOperation, TypeError):
			rounding = settings_obj.rounding_step

		moved = (
			base_state != settings_obj.base_state
			or base_lga != settings_obj.base_lga
			or base_city != (settings_obj.base_city or '')
		)

		# Shop colour is independent of delivery location: a vendor must be
		# able to change it without first filling in base state/LGA.
		color_changed = theme_color != (request.store.theme_color or '')
		if color_changed:
			request.store.theme_color = theme_color
			request.store.save(update_fields=['theme_color'])

		# Shop branding: logo, layout, font. Handled independently so a vendor
		# can update appearance without touching delivery settings.
		branding_changed = False
		layout_val = (request.POST.get('layout') or '').strip()
		if layout_val and layout_val in dict(request.store.LAYOUT_CHOICES):
			if layout_val != request.store.layout:
				request.store.layout = layout_val
				branding_changed = True
		font_family_val = (request.POST.get('shop_font_family') or '').strip()
		if font_family_val and font_family_val in dict(request.store.FONT_FAMILY_CHOICES):
			if font_family_val != request.store.shop_font_family:
				request.store.shop_font_family = font_family_val
				branding_changed = True
		font_style_val = (request.POST.get('shop_font_style') or '').strip()
		if font_style_val and font_style_val in dict(request.store.FONT_STYLE_CHOICES):
			if font_style_val != request.store.shop_font_style:
				request.store.shop_font_style = font_style_val
				branding_changed = True
		if 'logo' in request.FILES:
			request.store.logo = request.FILES['logo']
			branding_changed = True
		if branding_changed:
			request.store.save()
			messages.success(request, 'Shop branding updated.')

		if not base_state and not base_lga:
			# Colour-only (or no-op) submit: location not being changed, so do
			# not demand base state/LGA.
			pass
		elif not base_state or not base_lga:
			messages.error(request, 'Choose both a base state and a base LGA.')
			return redirect('stores_vendor:delivery_settings')
		elif not DeliveryLocation.objects.filter(
			state__iexact=base_state, lga__iexact=base_lga
		).exists():
			messages.error(
				request,
				f'"{base_lga}" is not a known LGA in {base_state}.',
			)
			return redirect('stores_vendor:delivery_settings')
		elif not base_city:
			messages.error(request, 'Choose a base town for your delivery location.')
			return redirect('stores_vendor:delivery_settings')
		else:
			base_city_valid = Town.objects.filter(
				city__state__iexact=base_state,
				lga__lga__iexact=base_lga,
				name__iexact=base_city,
				is_active=True,
			).exists()
			if not base_city_valid:
				messages.error(
					request,
					f'"{base_city}" is not a known town in {base_lga}, {base_state}.',
				)
				return redirect('stores_vendor:delivery_settings')
			settings_obj.base_state = base_state
			settings_obj.base_lga = base_lga
			settings_obj.base_city = base_city
			settings_obj.base_price = base_price
			settings_obj.base_price_medium = base_price_medium
			settings_obj.base_price_large = base_price_large
			settings_obj.rounding_step = rounding
			settings_obj.base_latitude = None
			settings_obj.base_longitude = None
			settings_obj.save()
			recalc = moved or 'recalculate' in request.POST
			location_saved = True

		if color_changed and (not base_state or not base_lga):
			messages.success(request, 'Shop colour updated.')

		if recalc:
			import threading

			def _recalc():
				try:
					reassign_bands_from_base(settings_obj.store)
				except Exception:
					import logging
					logging.getLogger(__name__).exception(
						'Background band recalc failed for store %s',
						getattr(settings_obj.store, 'pk', None),
					)
				finally:
					from django.db import connection
					connection.close()

			threading.Thread(target=_recalc, daemon=True).start()
			messages.success(
				request,
				f'Saved. Delivery zones are being recalculated in the background '
				f'from {base_location_label(settings_obj)}.',
			)
		if location_saved:
			if recalc:
				pass
			else:
				messages.success(
					request, 'Saved. Delivery location and pricing updated.'
				)
		if request.POST.get('next') == 'application':
			return redirect('stores_vendor:application')
		return redirect('stores_vendor:delivery_settings')

	# Shown read-only, so the vendor can see which states are on offer without
	# being able to change them: that list belongs to the platform owner.
	states = sorted(NIGERIA_STATES.keys())
	active = set(
		DeliveryState.objects.filter(is_active=True).values_list('name', flat=True)
	)
	state_list_is_read_only = True
	lgas = list(
		DeliveryLocation.objects.filter(
			state__iexact=settings_obj.base_state
		).order_by('lga').values_list('lga', flat=True)
	)
	# Fall back to the static Nigeria state/LGA list when the live database
	# has not been seeded with delivery locations, so the dropdowns are
	# never empty for a known state.
	if not lgas:
		lgas = list(NIGERIA_STATES.get(settings_obj.base_state or '', []))
	cities = list(lgas)
	cms_base_towns = list(
		Town.objects.filter(
			city__state__iexact=settings_obj.base_state,
			lga__lga__iexact=settings_obj.base_lga,
			is_active=True,
			is_reviewed=True,
			needs_decision=False,
		).order_by('sort_order', 'name').values_list('name', flat=True)
	)
	saved_delivery_states = {
		(name or '').strip().casefold()
		for name in StoreDeliveryState.objects.filter(
			store=settings_obj.store, is_active=True
		).values_list('name', flat=True)
	}
	# Render the exact canonical state labels used by the checkbox list. This
	# keeps a saved value such as "delta " or "DELTA" visibly checked.
	vendor_delivery_states = {
		state for state in states if state.strip().casefold() in saved_delivery_states
	}
	vendor_state_options = [
		{
			'name': state,
			'is_selected': state.strip().casefold() in saved_delivery_states,
			'is_base': state.strip().casefold() == (settings_obj.base_state or '').strip().casefold(),
		}
		for state in states
	]
	coverage_states = set(vendor_delivery_states)
	coverage_states.add(settings_obj.base_state)
	cms_towns_qs = Town.objects.filter(
		city__state__in=coverage_states,
		is_active=True,
		is_reviewed=True,
		needs_decision=False,
	).select_related('city', 'lga').order_by(
		'city__state', 'lga__lga', 'city__sort_order', 'sort_order', 'name'
	)
	if not cms_towns_qs.exists():
		cms_towns_qs = Town.objects.filter(
			city__state__in=coverage_states,
			is_active=True,
		).select_related('city', 'lga').order_by(
			'city__state', 'lga__lga', 'city__sort_order', 'sort_order', 'name'
		)
	cms_towns = list(cms_towns_qs)

	# Check if town catalog is sufficiently populated for full Nigeria coverage.
	# Used to warn vendor if towns aren't available yet (background seed running).
	town_catalog_ready = Town.objects.filter(is_active=True).count() >= 5000
	cms_town_groups = []
	base_lga_lower = (settings_obj.base_lga or '').lower()
	for state_name in sorted(coverage_states, key=lambda value: value.lower()):
		state_lgas = []
		state_towns = [town for town in cms_towns if town.city.state == state_name]
		for town in state_towns:
			lga_name = town.lga.lga
			group = next((item for item in state_lgas if item['lga'] == lga_name), None)
			if group is None:
				group = {'lga': lga_name, 'towns': [],
						 'is_base_lga': lga_name.lower() == base_lga_lower}
				state_lgas.append(group)
			group['towns'].append(town)
		cms_town_groups.append({
			'state': state_name,
			'is_base': state_name.lower() == (settings_obj.base_state or '').lower(),
			'lgas': state_lgas,
		})
	vendor_covered_towns = set(
		StoreTownDelivery.objects.filter(
			store=settings_obj.store, is_active=True,
		).values_list('town_id', flat=True)
	)

	# Include the base town in covered towns for display, so the vendor
	# sees it pre-checked in the "Towns you deliver to" section.
	if settings_obj.base_state and settings_obj.base_lga and settings_obj.base_city:
		base_town = Town.objects.filter(
			city__state__iexact=settings_obj.base_state,
			lga__lga__iexact=settings_obj.base_lga,
			name__iexact=settings_obj.base_city,
			is_active=True,
		).first()
		if base_town:
			vendor_covered_towns.add(base_town.pk)

	# Annotate each LGA/state group with how many towns are selected, so the
	# summary is visible without expanding the accordions.
	for group in cms_town_groups:
		state_selected = 0
		state_total = 0
		for lg in group['lgas']:
			sel = sum(1 for t in lg['towns'] if t.id in vendor_covered_towns)
			lg['selected_count'] = sel
			lg['total_count'] = len(lg['towns'])
			state_selected += sel
			state_total += len(lg['towns'])
		group['selected_count'] = state_selected
		group['total_count'] = state_total

	return render(request, 'stores/vendor/delivery_settings.html', {
		'store': request.store,
		'delivery_settings': settings_obj,
		'base_label': base_location_label(settings_obj),
		'cms_states': states,
		'vendor_state_options': vendor_state_options,
		'cms_active_states': active,
		'vendor_delivery_states': vendor_delivery_states,
		'cms_towns': cms_towns,
		'cms_town_groups': cms_town_groups,
		'vendor_covered_towns': vendor_covered_towns,
		'cms_base_lgas': lgas,
		'cms_base_cities': cities,
		'cms_base_towns': cms_base_towns,
		'zones': StoreDeliveryBand.objects.filter(store=settings_obj.store),
		'base_coords': resolve_base_coordinates(settings_obj),
		'read_only': False,
		'town_catalog_ready': town_catalog_ready,
	})
