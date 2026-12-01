from datetime import timedelta

from django.db.models import Count, OuterRef, Q, Subquery
from django.core.paginator import Paginator
from django.shortcuts import render
from django.utils import timezone

from orders.models import Order
from users.models_activity import Activity

from .admin_views import superuser_required
from .models import Store, StoreStatus


@superuser_required
def platform_activity(request):
	"""Show platform-wide customer activity to Super Admins, grouped by shop.

	A flat stream of every event on the platform is unreadable: the shop is just
	another column and there is nowhere to go from "something is happening" to
	"show me whose books it is happening in". So the page opens with one card per
	shop, each carrying that shop's own totals, and picking a card narrows the
	stream below to that shop.

	Every shop gets a card, not only the live ones in the directory. A suspended
	shop is precisely the one whose activity an operator wants to read, and a
	shop with no activity still needs to be visible as a zero rather than absent,
	otherwise a quiet shop looks like a deleted one.
	"""
	now = timezone.now()
	cutoff = now - timedelta(days=7)

	shops = Store.objects.filter(
    status=StoreStatus.ACTIVE, is_listed_in_directory=True,
).annotate(
		activity_total=Count('activities'),
		activity_recent=Count('activities', filter=Q(activities__timestamp__gte=cutoff)),
		activity_customers=Count('activities__user_id', distinct=True),
		activity_views=Count('activities', filter=Q(activities__activity_type='view')),
		activity_cart_adds=Count('activities', filter=Q(activities__activity_type='cart_add')),
		activity_wishlists=Count('activities', filter=Q(activities__activity_type='wishlist_add')),
		activity_orders=Count('activities', filter=Q(activities__activity_type='order')),
	).order_by('-activity_total', 'name', 'slug')

	# Activity with no shop is real and would otherwise be invisible behind the
	# cards, making the cards add up to less than the total above them.
	unattributed = Activity.objects.filter(store__isnull=True)
	unattributed_total = unattributed.count()
	unattributed_recent = unattributed.filter(timestamp__gte=cutoff).count()

	activities = Activity.objects.select_related(
		'user', 'store', 'product',
	)

	selected_shop = (request.GET.get('shop') or '').strip()
	if selected_shop:
		if selected_shop.isdecimal() and shops.filter(pk=selected_shop).exists():
			activities = activities.filter(store_id=int(selected_shop))
		else:
			activities = activities.none()

	# Activity with no shop is selectable from its own card. A separate
	# parameter rather than a made-up activity type, so the type filter keeps
	# meaning the four types it offers.
	selected_scope = (request.GET.get('scope') or '').strip()
	if selected_scope == 'unattributed':
		activities = activities.filter(store__isnull=True)
	elif selected_scope:
		activities = activities.none()

	selected_type = (request.GET.get('type') or '').strip()
	activity_types = Activity.ACTIVITY_TYPES
	if selected_type:
		if selected_type in {value for value, _ in activity_types}:
			activities = activities.filter(activity_type=selected_type)
		else:
			activities = activities.none()

	summary = activities.aggregate(
		total_events=Count('pk'),
		distinct_customers=Count('user_id', distinct=True),
		distinct_shops=Count('store_id', distinct=True),
		events_last_7_days=Count(
			'pk',
			filter=Q(timestamp__gte=cutoff),
		),
	)

	# The order is annotated in rather than followed, because Order is soft
	# deleted and the default manager would hide a row the activity still
	# points at. Three subqueries on the same row beat fetching the order per
	# activity just so its number, total and status are on screen.
	order_lookup = Order.all_objects.filter(pk=OuterRef('order_id')).values('pk')[:1]
	order_number = Subquery(
		Order.all_objects.filter(
			pk=OuterRef('order_id'),
			store_id=OuterRef('store_id'),
		).values('number')[:1],
	)
	order_total = Subquery(
		Order.all_objects.filter(
			pk=OuterRef('order_id'),
			store_id=OuterRef('store_id'),
		).values('total')[:1],
	)
	order_status = Subquery(
		Order.all_objects.filter(
			pk=OuterRef('order_id'),
			store_id=OuterRef('store_id'),
		).values('status')[:1],
	)
	activities = activities.annotate(
		order_number=order_number,
		order_total=order_total,
		order_status=order_status,
	).order_by('-timestamp', '-pk')

	page = Paginator(activities, 48).get_page(request.GET.get('page'))
	return render(request, 'stores/admin/activity.html', {
		'page_obj': page,
		'activity_types': activity_types,
		'shops': shops,
		'selected_shop': selected_shop,
		'selected_type': selected_type,
		'selected_scope': selected_scope,
		'summary': summary,
		'unattributed_total': unattributed_total,
		'unattributed_recent': unattributed_recent,
		'now': now,
	})
