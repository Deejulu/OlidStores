from django.db.models import Q
from django.http import JsonResponse
from django.urls import reverse
from django.views.decorators.http import require_GET, require_POST
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404

from core.chat_roles import get_chat_role
from stores.models import Store


def _task(title, detail, action, url):
	return {
		'title': title,
		'detail': detail,
		'action': action,
		'url': url,
	}


def _tour_step(title, detail, action, url):
	return {
		'title': title,
		'detail': detail,
		'action': action,
		'url': url,
	}


def _unread_notification_count(user, store=None):
	from users.models_notification import Notification

	notifications = Notification.objects.filter(
		Q(user=user) | Q(user__isnull=True),
		is_read=False,
	)
	if store is not None:
		notifications = notifications.filter(
			Q(store=store) | Q(store__isnull=True),
		)
	return notifications.count()


def _admin_guidance(user):
	return {
		'authenticated': True,
		'user_id': user.pk,
		'role': 'admin',
		'role_label': 'admin',
		'tasks': [
			_task(
				'You are logged in as an administrator',
				'You have full access to platform configuration, shop management, and all user accounts.',
				'Open admin dashboard',
				reverse('admin_dashboard:dashboard_home'),
			),
		],
		'tour_steps': [
			_tour_step(
				'Admin dashboard overview',
				'The admin dashboard gives you access to all platform configuration, shop management, and user accounts.',
				'Open admin dashboard',
				reverse('admin_dashboard:dashboard_home'),
			),
		],
	}


def _build_guidance(user, *, vendor_application_page=False, mode=None):
	from orders.models import Order
	from products.models import Product
	from stores.models import Store, StoreStatus
	from stores.scopes import vendor_mode_enabled, vendor_store_for

	actual_role = get_chat_role(user)
	admin_customer_mode = actual_role == 'admin' and mode == 'customer'
	admin_vendor_mode = actual_role == 'admin' and mode == 'vendor'
	if actual_role == 'admin' and not (admin_customer_mode or admin_vendor_mode):
		return _admin_guidance(user)

	if admin_vendor_mode and (
		not vendor_mode_enabled()
		or not (
			user.store_memberships.exists()
			or Store.objects.filter(owner=user).exclude(
				status=StoreStatus.ACTIVE,
			).exists()
		)
	):
		return _admin_guidance(user)

	store = None
	if vendor_mode_enabled() and not admin_customer_mode:
		store = vendor_store_for(user)
		if store is None:
			store = (
				Store.objects
				.filter(owner=user)
				.order_by('-created_at', '-pk')
				.first()
			)

	is_vendor = not admin_customer_mode and (store is not None or (
		vendor_mode_enabled() and vendor_application_page
	))
	tasks = []

	if is_vendor:
		application_url = reverse('stores_vendor:application')
		payout_url = reverse('stores_vendor:payout')
		if store is None or store.status == StoreStatus.DRAFT:
			tasks.append(_task(
				'Your shop application is still a draft',
				'Complete the application and submit your shop for approval.',
				'Continue application',
				application_url,
			))
		elif store.status == StoreStatus.SUBMITTED:
			tasks.append(_task(
				'Your shop is awaiting approval',
				'We will update you when the review is complete.',
				'Check application',
				application_url,
			))
		elif store.status in (StoreStatus.APPROVED, StoreStatus.PAYOUT_SETUP_PENDING):
			tasks.append(_task(
				'Finish payout setup to activate your shop',
				'Your shop has been approved. Complete the remaining payout verification to go live.',
				'Complete payout setup',
				payout_url,
			))
		elif store.status == StoreStatus.VERIFICATION_FAILED:
			tasks.append(_task(
				'Your payout details need attention',
				'Correct the details requested during verification, then retry the setup.',
				'Review payout details',
				application_url,
			))
		elif store.status == StoreStatus.SUSPENDED:
			tasks.append(_task(
				'Your shop is currently paused',
				'Contact support to understand what is needed before your shop can resume.',
				'Contact support',
				reverse('core:contact'),
			))

		pending_orders = (
			Order.objects.filter(store=store, status='Pending').count()
			if store is not None else 0
		)
		if pending_orders:
			tasks.append(_task(
				f'{pending_orders} order{"s" if pending_orders != 1 else ""} need'
				f'{"s" if pending_orders == 1 else ""} your response',
				'Review new orders in your vendor dashboard.',
				'Review orders',
				reverse('stores_vendor:orders'),
			))

		if (
			store is not None
			and store.status == StoreStatus.ACTIVE
			and not Product.objects.filter(store=store).exists()
		):
			tasks.append(_task(
				'Your shop is live but has no products yet',
				'Add your first product so customers can start shopping.',
				'Add a product',
				reverse('stores_vendor:product_create'),
			))
	pending_customer_orders = Order.objects.filter(
		user=user,
		status='Pending',
	).count()
	if pending_customer_orders:
		tasks.append(_task(
			f'You have {pending_customer_orders} order'
			f'{"s" if pending_customer_orders != 1 else ""} awaiting an update',
			'Open your order history to see the latest status.',
			'View my orders',
			reverse('users:order_history'),
		))

	unread_notifications = _unread_notification_count(
		user,
		store=store if is_vendor else None,
	)
	if unread_notifications:
		tasks.append(_task(
			f'{unread_notifications} unread notification'
			f'{"s" if unread_notifications != 1 else ""}',
			'You have updates waiting in your notifications.',
			'View notifications',
			reverse('users:notifications'),
		))

	if is_vendor:
		if store is not None and store.status == StoreStatus.ACTIVE:
			tour_steps = [
				_tour_step(
					'Manage your shop',
					'Your dashboard brings together shop activity and settings.',
					'Open vendor dashboard',
					reverse('stores_vendor:home'),
				),
				_tour_step(
					'Organize your categories',
					'Create categories first so customers can browse your products more easily.',
					'Manage categories',
					reverse('stores_vendor:categories'),
				),
				_tour_step(
					'Add your products',
					'Create listings with clear descriptions, prices, stock, and images.',
					'Add a product',
					reverse('stores_vendor:product_create'),
				),
				_tour_step(
					'Set up your shop content',
					'Add the shop story, contact details, and other storefront content customers see.',
					'Manage shop content',
					reverse('stores_vendor:content'),
				),
				_tour_step(
					'Respond to orders',
					'Review new orders and update their fulfilment status.',
					'Open vendor orders',
					reverse('stores_vendor:orders'),
				),
				_tour_step(
					'Keep up with updates',
					'Check notifications and support replies for important updates.',
					'View notifications',
					reverse('users:notifications'),
				),
			]
		elif store is not None and store.status == StoreStatus.SUBMITTED:
			tour_steps = [
				_tour_step(
					'Your application is with the review team',
					'Your shop must be approved before it can go live. Check the application page for status updates.',
					'Check application status',
					application_url,
				),
				_tour_step(
					'Complete payout verification when prompted',
					'After approval, follow the payout setup step if it is still required to activate your shop.',
					'Review application',
					application_url,
				),
				_tour_step(
					'Product and content tools unlock after activation',
					'Categories, products, and shop content management are available once your shop is active.',
					'Check application status',
					application_url,
				),
			]
		elif store is not None and store.status in (
			StoreStatus.APPROVED,
			StoreStatus.PAYOUT_SETUP_PENDING,
		):
			tour_steps = [
				_tour_step(
					'Finish payout setup',
					'Your shop has been approved. Complete payout verification before it can become active.',
					'Complete payout setup',
					payout_url,
				),
				_tour_step(
					'Your shop tools unlock when it is active',
					'After activation, use the dashboard to manage categories, products, and shop content.',
					'Review payout setup',
					payout_url,
				),
			]
		elif store is not None and store.status == StoreStatus.VERIFICATION_FAILED:
			tour_steps = [
				_tour_step(
					'Correct your payout details',
					'Review the verification message, update the requested details, and retry payout verification.',
					'Review payout details',
					application_url,
				),
				_tour_step(
					'Add products after your shop is active',
					'Categories, products, and shop content management unlock after approval and successful activation.',
					'Check application status',
					application_url,
				),
			]
		elif store is not None and store.status == StoreStatus.SUSPENDED:
			tour_steps = [
				_tour_step(
					'Contact support about your paused shop',
					'Support can explain what is needed before your shop and its vendor tools can resume.',
					'Contact support',
					reverse('core:contact'),
				),
			]
		else:
			tour_steps = [
				_tour_step(
					'Review your shop information',
					'Confirm your shop, contact, delivery, and payout details before submission.',
					'Review application',
					application_url,
				),
				_tour_step(
					'Submit your shop for approval',
					'Submit the completed application so the team can review your shop.',
					'Submit application',
					application_url,
				),
				_tour_step(
					'Product and content tools unlock after activation',
					'You will be able to set up categories, products, and shop content after approval and activation.',
					'Check application status',
					application_url,
				),
			]
		role = 'vendor'
	else:
		tour_steps = [
			_tour_step(
				'Get your account ready',
				'Manage saved delivery addresses here. At checkout, you will still confirm your delivery location and street address.',
				'Manage addresses',
				reverse('users:addresses'),
			),
			_tour_step(
				'Find shops and products',
				'Explore independent shops or browse the marketplace catalog by product and category.',
				'Browse shops',
				reverse('stores_platform:directory'),
			),
			_tour_step(
				'Check a product before choosing',
				'Review its description, price, availability, options such as size or color, and customer reviews before adding it.',
				'Browse products',
				reverse('stores_platform:catalog'),
			),
			_tour_step(
				'Save items for later',
				'Use your wishlist to keep products you may want to come back to.',
				'Open my wishlist',
				reverse('users:wishlist'),
			),
			_tour_step(
				'Review your cart',
				'Check the products and quantities you selected. Update or remove items before you place the order.',
				'Open my cart',
				reverse('orders:cart'),
			),
			_tour_step(
				'Confirm delivery and payment',
				'Choose your delivery location, enter the street address, and review the delivery fee, total, and payment options shown before paying.',
				'Continue to checkout',
				reverse('orders:checkout'),
			),
			_tour_step(
				'Follow your order',
				'Check order status and any shipping or tracking details. Use a cancellation option only if it is available for that order.',
				'View my orders',
				reverse('users:order_history'),
			),
			_tour_step(
				'Know where to get help',
				'Check the current returns policy for eligibility and next steps, or contact support about a specific order. Never share passwords or payment PINs.',
				'Read returns policy',
				reverse('core:returns_policy'),
			),
		]
		role = 'customer'

	return {
		'authenticated': True,
		'user_id': user.pk,
		'role': role,
		'role_label': 'vendor' if is_vendor else 'customer',
		'tasks': tasks,
		'tour_steps': tour_steps,
		'onboarding_tour_completed': bool(
			is_vendor and store is not None and store.onboarding_tour_completed
		),
		'onboarding_required': bool(
			is_vendor
			and store is not None
			and store.status in (StoreStatus.DRAFT, StoreStatus.SUBMITTED)
			and not store.onboarding_tour_completed
		),
		'shop_name': (store.name if (is_vendor and store is not None) else ''),
	}


@require_GET
def assistant_guidance(request):
	if not request.user.is_authenticated:
		return JsonResponse({
			'authenticated': False,
			'tasks': [],
			'tour_steps': [],
		})
	vendor_application_page = (
		request.GET.get('page') == reverse('stores_vendor:application')
	)
	return JsonResponse(_build_guidance(
		request.user,
		vendor_application_page=vendor_application_page,
		mode=request.GET.get('mode'),
	))


@require_POST
@login_required
def mark_onboarding_tour_complete(request):
	"""Mark the compulsory shop setup tour as complete for the vendor's store."""
	from stores.scopes import vendor_store_for
	store = vendor_store_for(request.user)
	if store is None:
		store = (
			Store.objects
			.filter(owner=request.user)
			.order_by('-created_at', '-pk')
			.first()
		)
	if store is None:
		return JsonResponse({'error': 'No store found.'}, status=404)
	store.onboarding_tour_completed = True
	store.save(update_fields=['onboarding_tour_completed'])
	return JsonResponse({'ok': True, 'onboarding_tour_completed': True})
