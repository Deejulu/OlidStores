from django.db.models import Q
from django.http import JsonResponse
from django.urls import reverse
from django.views.decorators.http import require_GET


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


def _build_guidance(user, *, vendor_application_page=False):
	from orders.models import Order
	from products.models import Product
	from stores.models import Store, StoreStatus
	from stores.scopes import vendor_mode_enabled, vendor_store_for

	store = None
	if vendor_mode_enabled():
		store = vendor_store_for(user)
		if store is None:
			store = (
				Store.objects
				.filter(owner=user)
				.order_by('-created_at', '-pk')
				.first()
			)

	is_vendor = store is not None or (
		vendor_mode_enabled() and vendor_application_page
	)
	tasks = []

	if is_vendor:
		application_url = reverse('stores_vendor:application')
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
		elif store.status in (
			StoreStatus.APPROVED,
			StoreStatus.PAYOUT_SETUP_PENDING,
			StoreStatus.VERIFICATION_FAILED,
		):
			tasks.append(_task(
				'Your shop setup needs attention',
				'Review your application and complete any requested payout details.',
				'Review setup',
				application_url,
			))
		elif store.status == StoreStatus.SUSPENDED:
			tasks.append(_task(
				'Your shop is currently paused',
				'Open your vendor dashboard to review your shop status.',
				'Open dashboard',
				reverse('stores_vendor:home'),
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
					'Add products',
					'Create product listings and organize them into categories.',
					'Add your first product',
					reverse('stores_vendor:product_create'),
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
		else:
			tour_steps = [
				_tour_step(
					'Complete your shop application',
					'Add your shop information and the required payout details.',
					'Open my application',
					application_url,
				),
				_tour_step(
					'Submit your shop for approval',
					'Once the application is complete, submit it for review.',
					'Continue application',
					application_url,
				),
				_tour_step(
					'Check for updates',
					'You can return here to check your application and read notifications.',
					'View notifications',
					reverse('users:notifications'),
				),
			]
		role = 'vendor'
	else:
		tour_steps = [
			_tour_step(
				'Discover shops',
				'Explore the marketplace and choose a shop.',
				'Browse shops',
				reverse('stores_platform:directory'),
			),
			_tour_step(
				'Find something you like',
				'Browse products from participating shops.',
				'Browse products',
				reverse('stores_platform:catalog'),
			),
			_tour_step(
				'Review your cart and check out',
				'Add products to your cart, then continue to checkout.',
				'Open my cart',
				reverse('orders:cart'),
			),
			_tour_step(
				'Track your orders',
				'Your account keeps your order history and status updates together.',
				'View my orders',
				reverse('users:order_history'),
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
	))
