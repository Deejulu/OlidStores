"""Super Admin oversight of every shop.

This is cross-store surface number 3, and it is exempt BY DESIGN: the platform
has to be able to see every shop, its orders and its money. The rule that no
vendor sees another's data binds vendors, not David.

What must still hold:
  - every access to another shop's data is AUDIT LOGGED, so a shop's owner can
    be told what was looked at;
  - "view as vendor" is read-only and is NOT a session switch: it never gives
    the admin the vendor's permissions, it only renders the vendor's own view;
  - the whole section is behind VENDOR_MODE.
"""

from decimal import Decimal, DecimalException
import logging
import time

from django.contrib import messages
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth.views import redirect_to_login
from django.conf import settings
from django.db import connection, transaction
from django.db.models import (
	Avg,
	Count,
	DecimalField,
	ExpressionWrapper,
	F,
	Max,
	Min,
	OuterRef,
	Q,
	Subquery,
	Sum,
)
from django.db.models.deletion import ProtectedError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from products.models import Product
from stores.models import Store, StoreMembership, StoreMembershipRole, StoreStatus, StoreStatusEvent, Payout
from delivery.models import StoreDeliveryState, StoreTownDelivery

from .ledger import (
	EARNING_STATUSES,
	current_commission_rate,
	ledger_for,
	order_entitlement,
	store_payout_total,
	store_refund_total,
)
from .payouts import (
	PayoutSetupError,
	is_split_stale,
	setup_payout,
	split_enabled as payout_split_enabled,
	stores_with_stale_splits,
)
from .scopes import vendor_mode_enabled, vendor_store_for
from .utils import get_default_store
from .settings import commission_rate, set_commission_rate
from .ledger import current_commission_rate_for


from orders.models import Order, PaymentTransaction
from stores.models import Payout, Refund, StoreAdjustment, VendorConversation, VendorMessage
from delivery.models import StoreDeliveryBand, StoreDeliveryState, StoreTownDelivery


logger = logging.getLogger(__name__)


def platform_overview(request):
	"""Platform admin overview — redirect to the admin dashboard home."""
	from django.shortcuts import redirect
	return redirect('admin_dashboard:dashboard_home')


def superuser_required(view_func):
	"""The only decorator that grants cross-store read access.

	Named and separate so a reader can see at a glance which views are exempt
	from the vendor scoping rule. It also enforces VENDOR_MODE: with the flag
	off, admin oversight is not reachable either, because a half-configured shop
	must not be inspectable before the layer is switched on.
	"""
	def wrapper(request, *args, **kwargs):
		if not vendor_mode_enabled():
			raise Http404('Vendor features are not enabled.')
		user = request.user
		if not (user.is_active and user.is_superuser):
			return redirect_to_login(request.get_full_path())
		return view_func(request, *args, **kwargs)

	wrapper.__name__ = view_func.__name__
	wrapper.__doc__ = view_func.__doc__
	return wrapper


def oversight_summary(user):
	"""The numbers that answer "how is the platform doing".

	`platform` is every shop, and is cross-store by design because this is the
	operator's screen. There is deliberately no `own` half: the operator's shop is
	listed as an ordinary row on this page and its own numbers live on the
	Personal Shop page, because a list where your own shop is presented
	differently is a list you cannot compare.
	"""
	stores = Store.objects.all()
	by_status = {
		row['status']: row['n'] for row in stores.values('status').annotate(n=Count('id'))
	}

	period_start = timezone.now().replace(
		day=1, hour=0, minute=0, second=0, microsecond=0,
	)
	rate = current_commission_rate()
	commission_all = Decimal('0.00')
	commission_period = Decimal('0.00')

	# Aggregate gross goods in the database instead of looping over every
	# order in Python. Loading all orders and their items into memory caused
	# the gunicorn sync worker to be SIGKILLed (OOM) on the Vendors page.
	# A flat rate applied to the aggregated total differs from per-order
	# rounding by at most a few cents on a platform-level summary tile.
	earning = Order.objects.filter(status__in=EARNING_STATUSES)
	gross_expr = Sum(
		ExpressionWrapper(
			F('items__price') * F('items__quantity'),
			output_field=DecimalField(max_digits=14, decimal_places=2),
		)
	)
	rate_factor = Decimal(rate) / Decimal('100') if rate else Decimal('0')

	gross_all = earning.aggregate(total=gross_expr)['total'] or Decimal('0.00')
	commission_all = (gross_all * rate_factor).quantize(
		Decimal('0.01'), rounding='ROUND_HALF_UP'
	)

	gross_period = earning.filter(
		created_at__gte=period_start
	).aggregate(total=gross_expr)['total'] or Decimal('0.00')
	commission_period = (gross_period * rate_factor).quantize(
		Decimal('0.01'), rounding='ROUND_HALF_UP'
	)

	return {
		'vendor_count': stores.count(),
		'live_count': by_status.get(StoreStatus.ACTIVE, 0),
		'awaiting_approval': by_status.get(StoreStatus.SUBMITTED, 0),
		'needs_payout': by_status.get(StoreStatus.PAYOUT_SETUP_PENDING, 0),
		'verification_failed': by_status.get(StoreStatus.VERIFICATION_FAILED, 0),
		'suspended': by_status.get(StoreStatus.SUSPENDED, 0),
		'commission_period': commission_period,
		'commission_all': commission_all,
		'period_start': period_start,
		'commission_rate': current_commission_rate(),
		'payouts_wired': payout_split_enabled(),
	}


@superuser_required
def business_owners(request):
	"""Every shop, with the platform's numbers above the list.

	One page, deliberately. The summary and the list used to be two screens -
	"Platform Overview" and "All Vendors" - and having to choose between them to
	see either was the same problem as two dashboard links: two doors to the
	one job. The numbers sit at the top, the list they describe sits below, and
	the status tiles link into the list pre-filtered so the summary is a way into
	the work rather than a separate place to look.
	"""
	stores = Store.objects.all()
	search = (request.GET.get('q') or '').strip()
	if search:
		stores = stores.filter(
			Q(name__icontains=search) | Q(slug__icontains=search)
			| Q(owner__username__icontains=search)
		)
	status = request.GET.get('status') or ''
	if status:
		stores = stores.filter(status=status)

	stores = stores.annotate(
		product_count=Count('products', distinct=True),
		order_count=Count('orders', distinct=True),
		customer_count=Count('orders__user', distinct=True),
	).order_by('-created_at')

	# Revenue for every listed shop in one grouped query. This used to be one
	# aggregate per shop inside the loop, which is fine at six shops and a
	# problem at a hundred.
	revenues = {
		row['store_id']: row['revenue']
		for row in Order.objects.values('store_id').annotate(revenue=Sum('total'))
	}

	rows = []
	platform_store = get_default_store()
	for store in stores:
		rows.append({
			'store': store,
			'product_count': store.product_count,
			'order_count': store.order_count,
			'customer_count': store.customer_count,
			'revenue': revenues.get(store.pk) or Decimal('0.00'),
			# So the operator's own shop is not mistaken for a vendor waiting on
			# them. It is the platform: its sales land in the Paystack account
			# that receives them, so it needs no payout split.
			'is_platform_shop': (
				platform_store is not None and platform_store.pk == store.pk
			),
		})

	# Group shop rows by owner so an account with multiple shops is shown as one
	# vendor with a clear shop picker, rather than as unrelated cards.
	owner_groups = {}
	for row in rows:
		owner = row['store'].owner
		group = owner_groups.setdefault(owner.pk, {'owner': owner, 'shops': []})
		group['shops'].append(row)

	context = {
		'rows': rows,
		'vendor_groups': list(owner_groups.values()),
		'search': search,
		'status': status,
		'statuses': StoreStatus.choices,
		'vendor_mode': settings.VENDOR_MODE,
	}
	context.update(oversight_summary(request.user))
	# The operator's own shop is NOT separated out here. It gets a row and a
	# drill-down like every other shop, because a list where the admin's own shop
	# is presented differently is a list that cannot be compared. Its own numbers
	# live on the Personal Shop page, where they belong to being a vendor.
	context.pop('own', None)
	context.pop('own_shop_label', None)
	return render(request, 'stores/admin/business_owners.html', context)


@superuser_required
def vendor_shops(request, owner_id):
	"""Show one vendor account with tabs for each shop it owns."""
	from django.contrib.auth import get_user_model

	owner = get_object_or_404(get_user_model(), pk=owner_id)
	stores = Store.objects.filter(owner=owner).annotate(
		product_count=Count('products', distinct=True),
		order_count=Count('orders', distinct=True),
		customer_count=Count('orders__user', distinct=True),
	).order_by('-created_at')
	revenues = {
		row['store_id']: row['revenue']
		for row in Order.objects.filter(store__owner=owner)
		.values('store_id').annotate(revenue=Sum('total'))
	}
	rows = []
	platform_store = get_default_store()
	for store in stores:
		rows.append({
			'store': store,
			'product_count': store.product_count,
			'order_count': store.order_count,
			'customer_count': store.customer_count,
			'revenue': revenues.get(store.pk) or Decimal('0.00'),
			'is_platform_shop': platform_store is not None and platform_store.pk == store.pk,
		})
	selected_slug = request.GET.get('store')
	selected = next(
		(row for row in rows if row['store'].slug == selected_slug),
		rows[0] if rows else None,
	)
	return render(request, 'stores/admin/vendor_shops.html', {
		'owner': owner,
		'rows': rows,
		'selected': selected,
	})


@superuser_required
def payouts_dashboard(request):
	"""Platform-wide payout status for every vendor.

	Shows what each vendor has earned, what has been paid out, and what remains
	outstanding. Uses the ledger so the numbers match what the vendor sees.
	"""
	stores = Store.objects.all()
	search = (request.GET.get('q') or '').strip()
	if search:
		stores = stores.filter(
			Q(name__icontains=search) | Q(slug__icontains=search)
			| Q(owner__username__icontains=search)
		)
	status = request.GET.get('status') or ''
	if status:
		stores = stores.filter(status=status)

	stores = stores.select_related('owner').order_by('-created_at')

	rows = []
	for store in stores:
		if store == get_default_store():
			continue
		summary = ledger_for(store)
		last_payout = store.payouts.order_by('-paid_at').first()
		rows.append({
			'store': store,
			'earned': summary.gross_goods,
			'refunds': summary.refunds,
			'paid_out': summary.payouts,
			'outstanding': summary.outstanding,
			'last_payout_at': last_payout.paid_at if last_payout else None,
			'last_payout_amount': last_payout.amount if last_payout else None,
			'split_is_stale': is_split_stale(store),
			'has_subaccount': bool(store.paystack_subaccount_code),
			'has_split_code': bool(store.paystack_split_code),
			'commission_rate': current_commission_rate_for(store),
			'commission_override': store.commission_override,
		})

	context = {
		'rows': rows,
		'search': search,
		'status': status,
		'statuses': StoreStatus.choices,
		'vendor_mode': settings.VENDOR_MODE,
		'payouts_wired': payout_split_enabled(),
	}
	return render(request, 'stores/admin/payouts_dashboard.html', context)


@superuser_required
def store_payouts(request, store_slug):
	"""Payout history for one shop."""
	store = get_object_or_404(Store, slug=store_slug)
	_store_event(request, store, 'admin_viewed_store_payouts')

	summary = ledger_for(store)
	payouts = store.payouts.select_related('recorded_by').order_by('-paid_at')

	query = (request.GET.get('q') or '').strip()
	if query:
		payouts = payouts.filter(
			Q(note__icontains=query) | Q(id__icontains=query)
		)

	context = _shop_context(request, store, 'payouts')
	context.update({
		'page_obj': _page(request, payouts),
		'entitlement': summary.as_dict(),
		'query': query,
		'split_is_stale': is_split_stale(store),
		'current_commission_rate': commission_rate(),
		'effective_commission_rate': current_commission_rate_for(store),
		'payouts_wired': payout_split_enabled(),
	})
	return render(request, 'stores/admin/store_payouts.html', context)


@superuser_required
def store_record_payout(request, store_slug):
	"""Record a manual payout to a vendor.

	Does not move money itself: it records a transfer the admin already made
	outside Paystack (or a Paystack transfer with no split). Creates a Payout
	row so the outstanding balance drops, and notifies every shop member.
	"""
	store = get_object_or_404(Store, slug=store_slug)
	summary = ledger_for(store)

	if request.method != 'POST':
		return render(request, 'stores/admin/store_record_payout.html', {
			'store': store,
			'entitlement': summary.as_dict(),
		})

	amount_raw = (request.POST.get('amount') or '').strip()
	note = (request.POST.get('note') or '').strip()

	try:
		amount = Decimal(amount_raw)
	except (DecimalException, TypeError, ValueError):
		amount = None

	if not amount or amount <= 0:
		messages.error(request, 'Enter a valid amount greater than zero.')
		return redirect('stores_admin:admin_record_payout', store_slug=store.slug)

	if amount > summary.outstanding:
		messages.error(
			request,
			f'Cannot record ₦{amount:,.2f}: only ₦{summary.outstanding:,.2f} is outstanding.',
		)
		return redirect('stores_admin:admin_record_payout', store_slug=store.slug)

	payout = Payout.objects.create(
		store=store,
		amount=amount,
		paid_at=timezone.now(),
		note=note,
		recorded_by=request.user,
	)

	# Notify every shop member that a payout landed
	from stores.notifications import notify_shop_payout
	notify_shop_payout(store, amount, reference=note)

	messages.success(request, f'Recorded payout of ₦{amount:,.2f} to {store.name}.')
	return redirect('stores_admin:admin_store_payouts', store_slug=store.slug)


@superuser_required
def store_drilldown(request, store_slug):
	"""One shop in full, from the platform's side.

	"An admin needs to see everything happening" made concrete: who sells here
	(customers), what sells (products and their stock), what came in (orders,
	grouped by status rather than a flat list), and what was paid (transactions).
	Each list is derived from THIS shop's orders, never the user table, and each
	is capped so the page stays a page.

	Contact details are shown here for the same reason they are on the vendor's
	own customer list: the shop has a commercial relationship with these people,
	and a platform operator auditing that relationship needs to see who they are.
	It is still this shop's customers only - no customer of any other shop is
	in this query.
	"""
	store = get_object_or_404(Store, slug=store_slug)
	_store_event(request, store, 'admin_viewed_store')

	# If a subaccount was recorded locally but no longer exists on Paystack
	# (e.g. deleted by hand), reset the local state so the page reflects
	# reality and the vendor can be set up again.
	if store.paystack_subaccount_code:
		try:
			from paystack.client import PaystackClient
			from paystack.errors import NotFoundError
			from django.conf import settings as _settings
			PaystackClient(secret_key=_settings.PAYSTACK_SECRET).get_subaccount(
				store.paystack_subaccount_code
			)
		except NotFoundError:
			store.paystack_subaccount_code = ''
			store.paystack_split_code = ''
			store.save(update_fields=['paystack_subaccount_code', 'paystack_split_code', 'updated_at'])

	summary = ledger_for(store)
	recent_orders = (
		Order.objects.filter(store=store)
		.select_related('store')
		.prefetch_related('items')
		.order_by('-created_at')[:20]
	)
	product_count = Product.objects.filter(store=store).count()
	low_stock = Product.objects.filter(store=store, stock__lte=F('reorder_level')).count()

	# Who buys here. Same rule the vendor's own customer list follows: built
	# from this shop's orders, so a platform customer who never ordered here is
	# not in it at all.
	latest_for_customer = Order.objects.filter(
		store=store, user_id=OuterRef('user_id'),
	).order_by('-created_at', '-id')
	shop_customers = (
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
		.order_by('-spend', 'last_order_at')[:15]
	)
	customer_rows = [
		{
			'name': row['name'] or '(no name on order)',
			'email': row['email'] or '',
			'phone': row['phone'] or '',
			'order_count': row['order_count'],
			'spend': row['spend'] or Decimal('0.00'),
			'last_order_at': row['last_order_at'],
		}
		for row in shop_customers
	]

	# Orders grouped by status, so the shape of the shop's order book is visible
	# without reading twenty rows.
	status_split = {
		row['status']: row['n']
		for row in Order.objects.filter(store=store).values('status').annotate(n=Count('id'))
	}
	needs_attention = (
		Order.objects
		.filter(store=store, status__in=['Pending', 'Processing'])
		.select_related('store')
		.order_by('created_at')[:10]
	)

	# What was actually paid, and what has not been.
	payments = {
		'count': 0,
		'succeeded': 0,
		'pending': 0,
		'failed': 0,
		'succeeded_amount': Decimal('0.00'),
		'refunded_amount': Decimal('0.00'),
	}
	try:
		from orders.models import PaymentTransaction

		agg = PaymentTransaction.objects.filter(store=store).aggregate(
			count=Count('id'),
			succeeded=Count('id', filter=Q(status='success')),
			pending=Count('id', filter=Q(status='pending')),
			failed=Count('id', filter=Q(status='failed')),
			succeeded_amount=Sum('amount', filter=Q(status='success')),
		)
		payments.update({k: v for k, v in agg.items() if v is not None})
		payments['count'] = agg['count'] or 0
		payments['succeeded_amount'] = agg['succeeded_amount'] or Decimal('0.00')
	except Exception:
		# No payment table yet on a very early database: the panel says nothing
		# rather than the page 500ing over a secondary number.
		pass

	# What this shop sells, with its image, for the same "look at the shop"
	# reason the vendor panel shows one.
	shop_products = (
		Product.objects
		.filter(store=store)
		.select_related('category')
		.order_by('-created_at')[:12]
	)

	return render(request, 'stores/admin/store_drilldown.html', {
		'store': store,
		'section': 'overview',
		'section_counts': _section_counts(store),
		'entitlement': summary.as_dict(),
		'recent_orders': recent_orders,
		'product_count': product_count,
		'low_stock_count': low_stock,
		'status_events': store.status_events.all()[:20],
		'memberships': StoreMembership.objects.filter(store=store).select_related('user'),
		'split_is_stale': is_split_stale(store),
		'current_commission_rate': commission_rate(),
		'effective_commission_rate': current_commission_rate_for(store),
		'payouts_wired': payout_split_enabled(),

		# Vendor delivery coverage (states beyond base + covered LGAs/towns)
		'vendor_delivery_states': set(
			StoreDeliveryState.objects.filter(store=store, is_active=True
			).values_list('name', flat=True)
		),
		'vendor_covered_towns': set(
			StoreTownDelivery.objects.filter(store=store, is_active=True
			).values_list('town_id', flat=True)
		),

		# Detail: for each state the vendor delivers to, the LGAs and the
		# specific towns covered there.
		'vendor_coverage_groups': _store_coverage_groups(store),

		'customers': customer_rows,
		'customer_count': (
			Order.objects.filter(store=store, user__isnull=False)
			.values('user_id').distinct().count()
		),
		'status_split': status_split,
		'needs_attention': needs_attention,
		'payments': payments,
		'shop_products': shop_products,
		'storefront_url': f'/{store.slug}/',
		'approval_pct': (100 if (store.status in ('active', 'approved') and store.payout_verified_at)
		                 else (50 if store.status in ('active', 'approved') else 0)),
	})


@superuser_required
@require_POST
def store_status_change(request, store_slug):
	"""Approve, suspend or reactivate a shop, with a reason.

	The reason is not decoration: a suspended vendor has to be able to find out
	why, so it is written to the status event that the vendor dashboard reads.
	"""
	store = get_object_or_404(Store, slug=store_slug)
	action = (request.POST.get('action') or '').strip()
	note = (request.POST.get('note') or '').strip()

	allowed = {
		'approve': StoreStatus.APPROVED,
		'disapprove': StoreStatus.DRAFT,
		'suspend': StoreStatus.SUSPENDED,
		'reactivate': StoreStatus.ACTIVE,
		'submit': StoreStatus.SUBMITTED,
	}
	if action not in allowed:
		messages.error(request, 'Unknown action.')
		return redirect('stores_admin:admin_store', store.slug)

	previous = store.status

	# Approving is only meaningful once the two things that can go wrong have
	# not gone wrong: the vendor said they are ready, and there is a bank account
	# on file to pay them into. The details are confirmed BY THE OPERATOR -
	# offline, against the bank - because Paystack cannot verify a Nigerian
	# account number: probed live, it accepted account 0000000000 twice at one
	# bank and returned an unrelated name. Approving a shop with no bank details
	# gives a live shop with nowhere to pay it.
	if action == 'approve':
		if previous != StoreStatus.SUBMITTED:
			messages.error(
				request,
				f'{store.name} has not been submitted for approval yet (it is '
				f'{store.get_status_display().lower()}). The vendor submits their '
				f'shop when it is ready.',
			)
			return redirect('stores_admin:admin_store', store.slug)
		if not (store.account_number and store.bank_code and store.account_holder_name):
			messages.error(
				request,
				f'{store.name} has no bank details saved yet, so there is nowhere '
				f'to pay a vendor share. Ask the vendor to complete their payout '
				f'details and submit again.',
			)
			return redirect('stores_admin:admin_store', store.slug)
	if action == 'disapprove':
		if not note:
			messages.error(
				request,
				'A reason is required to disapprove a vendor. Enter it in the '
				'Reason field so the vendor knows what to fix.',
			)
			return redirect('stores_admin:admin_store', store.slug)

	target = allowed[action]

	store.status = target
	store.save(update_fields=['status', 'updated_at'])

	verb = {
		'approve': 'approved. Their shop is approved but stays private until payout '
		           'is wired (run "Approve payout").',
		'disapprove': 'disapproved and returned to draft. The vendor has been asked '
		              'to fix the issues and re-submit.',
		'suspend': 'suspended.',
		'reactivate': 'reactivated and public again.',
		'submit': 'marked as submitted.',
	}[action]

	# Approval and payout wiring are separate decisions (see store_setup_payout).
	# Approving only marks the shop approved; it does not make it public or
	# payable. The shop goes live only once payout setup succeeds, so a vendor
	# can never be publicly active without a verified payout account.

	StoreStatusEvent.objects.create(
		store=store,
		from_status=previous,
		to_status=store.status,
		actor=request.user,
		note=note or f'{action} by {request.user}',
	)

	# Keep the public /shops/ directory cache in sync with status changes.
	try:
		from .directory_views import invalidate_directory_cache
		invalidate_directory_cache()
	except Exception:
		logger.warning('Directory cache invalidation failed: shop_id=%s', store.pk)

	messages.success(request, f'{store.name} {verb}')
	return redirect('stores_admin:admin_store', store.slug)


@superuser_required
@require_POST
def store_reset_payout(request, store_slug):
	"""Clear a stale Paystack subaccount/split so payout can be set up again.

	Used when the subaccount was deleted on Paystack's side but the local
	database still holds its code.
	"""
	store = get_object_or_404(Store, slug=store_slug)
	note = (request.POST.get('note') or '').strip()
	disapprove = request.POST.get('action') == 'disapprove_payout'
	from paystack.client import PaystackClient
	from django.conf import settings as _settings
	client = PaystackClient(secret_key=_settings.PAYSTACK_SECRET)

	# Collect every split group on Paystack's side that references this
	# subaccount, so none of them keeps blocking deletion.
	codes_to_delete = set()
	if store.paystack_split_code:
		codes_to_delete.add(store.paystack_split_code)
	if store.paystack_subaccount_code:
		try:
			for split in (client.list_splits() or []):
				code = split.get('split_code')
				for sa in (split.get('subaccounts') or []):
					sa_code = sa.get('subaccount')
					if isinstance(sa_code, dict):
						sa_code = sa_code.get('subaccount_code')
					if sa_code == store.paystack_subaccount_code and code:
						codes_to_delete.add(code)
		except Exception:
			pass

	for code in codes_to_delete:
		try:
			client.delete_split_group(code)
		except Exception:
			pass

	# Deactivate the subaccount on Paystack's side too.
	if store.paystack_subaccount_code:
		try:
			client.update_subaccount(store.paystack_subaccount_code, active=False)
		except Exception:
			pass
	previous_status = store.status
	store.paystack_subaccount_code = ''
	store.paystack_split_code = ''
	store.paystack_split_commission_rate = None
	update_fields = ['paystack_subaccount_code', 'paystack_split_code',
		'paystack_split_commission_rate', 'updated_at']
	if disapprove and store.status == StoreStatus.ACTIVE:
		store.status = StoreStatus.APPROVED
		update_fields.append('status')
	store.save(update_fields=update_fields)
	if disapprove:
		StoreStatusEvent.objects.create(
			store=store, from_status=previous_status, to_status=store.status,
			actor=request.user, note=note or 'Payout disapproved by admin.',
		)
	if disapprove:
		messages.warning(
			request,
			f'{store.name} payout disapproved. Shop is no longer public until '
			f'payout is re-approved.',
		)
	else:
		messages.info(request, 'Payout state cleared. Run "Approve payout" to recreate it.')
	return redirect('stores_admin:admin_store', store.slug)
	
	
def _hard_delete_store_sql(store_id):
	"""Permanently delete a store and all attached rows using parameterized SQL.

	Bypasses Django's ORM Collector and per-row delete signals so removing a shop
	with thousands of delivery coverage/location/order/product rows runs in
	constant memory and avoids OOM kills and single-threaded request timeouts.
	Works on both PostgreSQL and SQLite.
	"""
	from core.models import ChatConversation
	from delivery.models import (
		StoreDeliveryBand,
		StoreDeliverySettings,
		StoreDeliveryState,
		StoreLocationBand,
		StoreTownDelivery,
	)
	from orders.models import (
		Cart,
		CartItem,
		Order,
		OrderAuditLog,
		OrderItem,
		PaymentTransaction,
	)
	from products.models import (
		Category,
		Product,
		ProductImage,
		ProductReview,
		ProductVariant,
		ReviewHelpful,
	)
	from stores.models import ShopShowcase
	from users.models import Wishlist
	from users.models_activity import Activity
	from users.models_notification import Notification

	qn = connection.ops.quote_name

	t_store = qn(Store._meta.db_table)
	t_adj = qn(StoreAdjustment._meta.db_table)
	t_refund = qn(Refund._meta.db_table)
	t_payout = qn(Payout._meta.db_table)
	t_vmsg = qn(VendorMessage._meta.db_table)
	t_vconv = qn(VendorConversation._meta.db_table)
	t_member = qn(StoreMembership._meta.db_table)
	t_event = qn(StoreStatusEvent._meta.db_table)
	t_showcase = qn(ShopShowcase._meta.db_table)

	t_order = qn(Order._meta.db_table)
	t_order_item = qn(OrderItem._meta.db_table)
	t_order_audit = qn(OrderAuditLog._meta.db_table)
	t_payment = qn(PaymentTransaction._meta.db_table)
	t_cart = qn(Cart._meta.db_table)
	t_cart_item = qn(CartItem._meta.db_table)

	t_cat = qn(Category._meta.db_table)
	t_prod = qn(Product._meta.db_table)
	t_var = qn(ProductVariant._meta.db_table)
	t_img = qn(ProductImage._meta.db_table)
	t_review = qn(ProductReview._meta.db_table)
	t_helpful = qn(ReviewHelpful._meta.db_table)
	t_wish_prod = qn(Wishlist.products.through._meta.db_table)

	t_dset = qn(StoreDeliverySettings._meta.db_table)
	t_dband = qn(StoreDeliveryBand._meta.db_table)
	t_lband = qn(StoreLocationBand._meta.db_table)
	t_town = qn(StoreTownDelivery._meta.db_table)
	t_dstate = qn(StoreDeliveryState._meta.db_table)

	t_chat = qn(ChatConversation._meta.db_table)
	t_activity = qn(Activity._meta.db_table)
	t_notif = qn(Notification._meta.db_table)

	# Order subqueries are evaluated BEFORE orders are deleted.
	order_ids_sql = f'SELECT id FROM {t_order} WHERE store_id = %s'
	prod_ids_sql = f'SELECT id FROM {t_prod} WHERE store_id = %s'
	var_ids_sql = f'SELECT id FROM {t_var} WHERE product_id IN ({prod_ids_sql})'
	band_ids_sql = f'SELECT id FROM {t_dband} WHERE store_id = %s'

	counts = {}
	statements = [
		# Append-only and order-child tables first.
		('store_adjustments_by_store', f'DELETE FROM {t_adj} WHERE store_id = %s'),
		('store_adjustments_by_order', f'DELETE FROM {t_adj} WHERE order_id IN ({order_ids_sql})'),
		('vendor_messages', f'DELETE FROM {t_vmsg} WHERE conversation_id IN (SELECT id FROM {t_vconv} WHERE store_id = %s)'),
		('refunds_by_store', f'DELETE FROM {t_refund} WHERE store_id = %s'),
		('refunds_by_order', f'DELETE FROM {t_refund} WHERE order_id IN ({order_ids_sql})'),
		('payouts', f'DELETE FROM {t_payout} WHERE store_id = %s'),
		('payment_order_unlinks', f'UPDATE {t_payment} SET order_id = NULL WHERE order_id IN ({order_ids_sql})'),
		('payments', f'DELETE FROM {t_payment} WHERE store_id = %s'),
		('vendor_conversations', f'DELETE FROM {t_vconv} WHERE store_id = %s'),
		('order_audit_logs', f'DELETE FROM {t_order_audit} WHERE order_id IN ({order_ids_sql})'),
		('order_items_by_order', f'DELETE FROM {t_order_item} WHERE order_id IN ({order_ids_sql})'),
		('order_items_unlink_variant', f'UPDATE {t_order_item} SET variant_id = NULL WHERE variant_id IN ({var_ids_sql})'),
		('order_items_unlink_product', f'UPDATE {t_order_item} SET product_id = NULL WHERE product_id IN ({prod_ids_sql})'),
		# Delete ALL orders for this store, including soft-deleted (is_deleted=True).
		('orders', f'DELETE FROM {t_order} WHERE store_id = %s'),
		# Detach any remaining orders referencing this store's delivery bands.
		('orders_unlink_band', f'UPDATE {t_order} SET delivery_band_id = NULL WHERE delivery_band_id IN ({band_ids_sql})'),
		# Carts and cart items.
		('cart_items_by_cart', f'DELETE FROM {t_cart_item} WHERE cart_id IN (SELECT id FROM {t_cart} WHERE store_id = %s)'),
		('cart_items_by_variant', f'DELETE FROM {t_cart_item} WHERE variant_id IN ({var_ids_sql})'),
		('cart_items_by_product', f'DELETE FROM {t_cart_item} WHERE product_id IN ({prod_ids_sql})'),
		('carts', f'DELETE FROM {t_cart} WHERE store_id = %s'),
		# Product children, wishlist M2M, products, then protected categories.
		('showcase', f'DELETE FROM {t_showcase} WHERE store_id = %s'),
		('showcase_by_product', f'DELETE FROM {t_showcase} WHERE product_id IN ({prod_ids_sql})'),
		('wishlist_products', f'DELETE FROM {t_wish_prod} WHERE product_id IN ({prod_ids_sql})'),
		('activities_unlink_product', f'UPDATE {t_activity} SET product_id = NULL WHERE product_id IN ({prod_ids_sql})'),
		('review_helpful', f'DELETE FROM {t_helpful} WHERE review_id IN (SELECT id FROM {t_review} WHERE product_id IN ({prod_ids_sql}))'),
		('product_reviews', f'DELETE FROM {t_review} WHERE product_id IN ({prod_ids_sql})'),
		('product_images', f'DELETE FROM {t_img} WHERE product_id IN ({prod_ids_sql})'),
		('product_variants', f'DELETE FROM {t_var} WHERE product_id IN ({prod_ids_sql})'),
		('products', f'DELETE FROM {t_prod} WHERE store_id = %s'),
		('categories', f'DELETE FROM {t_cat} WHERE store_id = %s'),
		# Delivery configuration (location bands protect delivery bands).
		('location_bands_by_store', f'DELETE FROM {t_lband} WHERE store_id = %s'),
		('location_bands_by_band', f'DELETE FROM {t_lband} WHERE band_id IN ({band_ids_sql})'),
		('delivery_bands', f'DELETE FROM {t_dband} WHERE store_id = %s'),
		('town_delivery', f'DELETE FROM {t_town} WHERE store_id = %s'),
		('delivery_states', f'DELETE FROM {t_dstate} WHERE store_id = %s'),
		('delivery_settings', f'DELETE FROM {t_dset} WHERE store_id = %s'),
		# Store memberships, status audit events, and SET_NULL references.
		('memberships', f'DELETE FROM {t_member} WHERE store_id = %s'),
		('status_events', f'DELETE FROM {t_event} WHERE store_id = %s'),
		('chat_conversations_unlink', f'UPDATE {t_chat} SET store_id = NULL WHERE store_id = %s'),
		('activities_unlink_store', f'UPDATE {t_activity} SET store_id = NULL WHERE store_id = %s'),
		('notifications_unlink_store', f'UPDATE {t_notif} SET store_id = NULL WHERE store_id = %s'),
		# Finally remove the store row itself.
		('store', f'DELETE FROM {t_store} WHERE id = %s'),
	]

	with connection.cursor() as cursor:
		for label, sql in statements:
			cursor.execute(sql, [store_id])
			if cursor.rowcount and cursor.rowcount > 0:
				counts[label] = cursor.rowcount
	return counts


@superuser_required
def store_delete(request, store_slug):
	"""Delete a shop and its owner account, with a confirmation step.

	GET shows the confirmation (with a record count and a Hard-delete option).
	POST action=confirm deletes only when there are no commercial records
	(refusing otherwise, so they are never silently destroyed). POST
	action=hard_delete removes the shop, its orders/payments/ledger and the
	owner account so the email and bank account can be reused - destructive and
	irreversible, intended for test/administrative cleanup.
	"""
	store = get_object_or_404(Store, slug=store_slug)

	if request.method == 'GET' or request.POST.get('action') not in ('confirm', 'hard_delete'):
		# Confirmation screen, with the records that would block a normal delete.
		record_counts = {
			'orders': Order.all_objects.filter(store=store).count(),
			'payments': PaymentTransaction.objects.filter(store=store).count(),
			'adjustments': StoreAdjustment.objects.filter(store=store).count(),
			'payouts': Payout.objects.filter(store=store).count(),
			'bands': StoreDeliveryBand.objects.filter(store=store).count(),
		}
		return render(
			request,
			'stores/admin/store_delete_confirm.html',
			{'store': store, 'record_counts': record_counts},
		)

	owner = store.owner
	store_id = store.pk
	store_name = store.name
	store_slug = store.slug
	hard_delete = request.POST.get('action') == 'hard_delete'
	started_at = time.monotonic()
	logger.info(
		'Vendor shop deletion requested: shop_id=%s shop_slug=%s owner_id=%s '
		'owner_username=%s action=%s',
		store_id, store_slug, owner.pk, owner.username, 'hard_delete' if hard_delete else 'normal_delete',
	)

	# Clear any Paystack payout state first so we never leave dangling codes.
	if store.paystack_subaccount_code or store.paystack_split_code:
		paystack_started = time.monotonic()
		logger.info(
			'Vendor shop deletion Paystack cleanup started: shop_id=%s split_code=%s subaccount_code=%s',
			store_id, bool(store.paystack_split_code), bool(store.paystack_subaccount_code),
		)
		try:
			from paystack.client import PaystackClient
			from django.conf import settings as _settings
			client = PaystackClient(secret_key=_settings.PAYSTACK_SECRET, timeout=8.0)
			if store.paystack_split_code:
				try:
					client.delete_split_group(store.paystack_split_code)
				except Exception:
					logger.warning(
						'Paystack delete_split_group failed during deletion: shop_id=%s',
						store_id,
					)
			if store.paystack_subaccount_code:
				try:
					client.update_subaccount(store.paystack_subaccount_code, active=False)
				except Exception:
					logger.warning(
						'Paystack update_subaccount failed during deletion: shop_id=%s',
						store_id,
					)
		except Exception:
			logger.warning('Paystack client setup failed during deletion: shop_id=%s', store_id)
		logger.info(
			'Vendor shop deletion Paystack cleanup finished: shop_id=%s elapsed=%.2fs',
			store_id, time.monotonic() - paystack_started,
		)
		store.paystack_subaccount_code = ''
		store.paystack_split_code = ''
		store.paystack_split_commission_rate = None

	if not hard_delete:
		# Regular delete: refuse if commercial records exist (never destroy them).
		blocked = (
			Order.all_objects.filter(store=store).exists()
			or PaymentTransaction.objects.filter(store=store).exists()
			or StoreAdjustment.objects.filter(store=store).exists()
			or Payout.objects.filter(store=store).exists()
		)
		if blocked:
			logger.warning(
				'Normal vendor shop deletion refused: shop_id=%s shop_slug=%s '
				'owner_id=%s orders=%s payments=%s adjustments=%s payouts=%s',
				store.pk, store_slug, owner.pk,
				Order.all_objects.filter(store=store).count(),
				PaymentTransaction.objects.filter(store=store).count(),
				StoreAdjustment.objects.filter(store=store).count(),
				Payout.objects.filter(store=store).count(),
			)
			messages.error(
				request,
				f'The shop "{store_name}" still has orders/payments/ledger records, so it '
				f'cannot be deleted without destroying them. Use "Hard delete" if you '
				f'intentionally want to remove everything (this cannot be undone), or '
				f'deactivate it instead (Status Actions).',
			)
			return redirect('stores_admin:admin_store', store_slug)
		# Delete the shop's non-commercial dependents with raw SQL so the request
		# does not depend on Django's ORM Collector (which can be slow / OOM on
		# Render and turn into a 502). Commercial records were already ruled out
		# by the blocked check above.
		try:
			with connection.cursor() as cursor:
				qn = connection.ops.quote_name
				def _d(table, where):
					cursor.execute(f'DELETE FROM {qn(table)} WHERE {where}', [store.pk])
				cursor.execute("DELETE FROM products_reviewhelpful WHERE review_id IN (SELECT id FROM products_productreview WHERE product_id IN (SELECT id FROM products_product WHERE store_id = %s))", [store.pk])
				_d('products_productreview', 'product_id IN (SELECT id FROM products_product WHERE store_id = %s)')
				_d('products_productimage', 'product_id IN (SELECT id FROM products_product WHERE store_id = %s)')
				_d('products_productvariant', 'product_id IN (SELECT id FROM products_product WHERE store_id = %s)')
				cursor.execute("UPDATE orders_orderitem SET product_id = NULL WHERE product_id IN (SELECT id FROM products_product WHERE store_id = %s)", [store.pk])
				_d('stores_storeshowcase', 'store_id = %s')
				_d('stores_storeshowcase', 'product_id IN (SELECT id FROM products_product WHERE store_id = %s)')
				_d('users_activity', 'product_id IN (SELECT id FROM products_product WHERE store_id = %s)')
				cursor.execute(f'UPDATE users_activity SET product_id = NULL WHERE product_id IN (SELECT id FROM products_product WHERE store_id = %s)', [store.pk])
				_d('products_product', 'store_id = %s')
				_d('products_category', 'store_id = %s')
				_d('orders_cartitem', 'cart_id IN (SELECT id FROM orders_cart WHERE store_id = %s)')
				_d('orders_cart', 'store_id = %s')
				_d('delivery_storelocationband', 'store_id = %s')
				_d('delivery_storedeliveryband', 'store_id = %s')
				_d('delivery_storedeliverystate', 'store_id = %s')
				_d('delivery_storetowndelivery', 'store_id = %s')
				_d('delivery_storedeliverysettings', 'store_id = %s')
				_d('stores_storemembership', 'store_id = %s')
				_d('stores_storestatusevent', 'store_id = %s')
				cursor.execute(f'UPDATE chat_conversation SET store_id = NULL WHERE store_id = %s', [store.pk])
				cursor.execute(f'UPDATE users_activity SET store_id = NULL WHERE store_id = %s', [store.pk])
				cursor.execute(f'UPDATE users_notification SET store_id = NULL WHERE store_id = %s', [store.pk])
				cursor.execute(f'DELETE FROM stores_store WHERE id = %s', [store.pk])
		except Exception as exc:
			logger.exception(
				'Normal vendor shop deletion failed: shop_id=%s shop_slug=%s owner_id=%s',
				store.pk, store_slug, owner.pk,
			)
			messages.error(
				request,
				f'The shop "{store_name}" could not be deleted because it is still '
				f'referenced. Use "Hard delete" if you want to remove everything.',
			)
			return redirect('stores_admin:admin_store', store_slug)
		other_store_exists = Store.objects.filter(owner=owner).exists()
		if not other_store_exists and not StoreMembership.objects.filter(user=owner).exists():
			try:
				owner.delete()
			except Exception:
				logger.exception(
					'Owner account deletion failed after normal shop deletion: '
					'shop_id=%s shop_slug=%s owner_id=%s',
					store.pk, store_slug, owner.pk,
				)
				messages.warning(
					request,
					f'The shop "{store_name}" was deleted, but the owner account could not be '
					f'fully removed because it is still referenced elsewhere.',
				)
			else:
				messages.success(request, f'Vendor shop "{store_name}" and its owner account were deleted.')
		else:
			messages.success(request, f'Vendor shop "{store_name}" was deleted; the shared owner account was retained.')
		return redirect('stores_admin:admin_business_owners')

	# Hard delete: remove the shop and every commercial/audit record attached to
	# it via parameterized SQL in dependency order (O(1) memory, no per-row ORM
	# cascade/signals, includes soft-deleted orders), then delete the owner
	# account if it is not shared with another shop.
	other_store_exists = Store.objects.filter(owner=owner).exclude(pk=store_id).exists()
	other_membership_exists = StoreMembership.objects.filter(user=owner).exclude(store_id=store_id).exists()
	owner_deleted = False
	owner_delete_warning = None
	deleted_counts = {}
	try:
		with transaction.atomic():
			logger.info('Hard delete SQL phase started: shop_id=%s shop_slug=%s', store_id, store_slug)
			deleted_counts = _hard_delete_store_sql(store_id)
			logger.info(
				'Hard delete SQL phase finished: shop_id=%s elapsed=%.2fs counts=%s',
				store_id, time.monotonic() - started_at, deleted_counts,
			)
			if not other_store_exists and not other_membership_exists:
				try:
					with transaction.atomic():
						owner.delete()
					owner_deleted = True
				except ProtectedError:
					logger.exception(
						'Owner account deletion blocked by protected relation after hard shop deletion: '
						'shop_id=%s shop_slug=%s owner_id=%s',
						store_id, store_slug, owner.pk,
					)
					owner_delete_warning = (
						f'Shop "{store_name}" and all attached records were permanently deleted, '
						f'but the owner account "{owner.username}" could not be removed because '
						f'it is still referenced by another record.'
					)
	except Exception as exc:
		logger.exception(
			'Hard vendor shop deletion failed: shop_id=%s shop_slug=%s owner_id=%s '
			'owner_username=%s elapsed=%.2fs',
			store_id, store_slug, owner.pk, owner.username, time.monotonic() - started_at,
		)
		messages.error(
			request,
			f'Hard delete failed while removing "{store_name}": {exc}. Nothing further was changed.',
		)
		return redirect('stores_admin:admin_store', store_slug)

	# Raw SQL deletes bypass post_delete signals, so invalidate caches explicitly.
	try:
		from .directory_views import invalidate_directory_cache
		from products.context_processors import invalidate_category_caches
		invalidate_directory_cache()
		invalidate_category_caches(store_id)
	except Exception:
		logger.warning('Cache invalidation after hard delete failed: shop_id=%s', store_id)

	logger.info(
		'Hard vendor shop deletion completed: shop_id=%s shop_slug=%s owner_id=%s '
		'owner_deleted=%s elapsed=%.2fs',
		store_id, store_slug, owner.pk, owner_deleted, time.monotonic() - started_at,
	)

	if owner_delete_warning:
		messages.warning(request, owner_delete_warning)
	elif other_store_exists or other_membership_exists:
		messages.success(request, f'Shop "{store_name}" and all attached records were permanently deleted. The shared owner account was retained.')
	else:
		messages.success(request, f'Shop "{store_name}", its attached records, and its owner account were permanently deleted.')
	return redirect('stores_admin:admin_business_owners')




@superuser_required
def store_edit(request, store_slug):
	"""Edit a vendor's shop profile (and owner contact details) as the admin."""
	store = get_object_or_404(Store, slug=store_slug)
	owner = store.owner

	if request.method == 'POST':
		store.name = (request.POST.get('name') or store.name).strip()
		store.tagline = (request.POST.get('tagline') or '').strip()
		store.contact_email = (request.POST.get('contact_email') or store.contact_email or '').strip()
		store.contact_phone = (request.POST.get('contact_phone') or store.contact_phone or '').strip()
		store.bank_name = (request.POST.get('bank_name') or store.bank_name or '').strip()
		store.bank_code = (request.POST.get('bank_code') or store.bank_code or '').strip()
		store.account_number = (request.POST.get('account_number') or store.account_number or '').strip()
		store.account_holder_name = (request.POST.get('account_holder_name') or store.account_holder_name or '').strip()
		# Owner login/contact details (email/phone) - not password.
		owner_email = (request.POST.get('owner_email') or '').strip()
		owner_phone = (request.POST.get('owner_phone') or '').strip()
		if owner_email:
			owner.email = owner_email
		if owner_phone:
			owner.phone = owner_phone
		try:
			store.save()
			owner.save()
		except Exception as exc:
			messages.error(request, f'Could not save changes: {exc}')
			return redirect('stores_admin:admin_store', store.slug)
		messages.success(request, 'Vendor details updated.')
		return redirect('stores_admin:admin_store', store.slug)

	return render(request, 'stores/admin/store_edit.html', {'store': store})


@superuser_required
def create_vendor(request):
	"""Admin creates a vendor (owner + draft shop) using the same form a vendor fills."""
	from users.forms import SignupForm
	from users.views_verification import (
		_create_user_while_hashing_answers,
		generate_unique_username_with_id,
	)
	from delivery.distance import reassign_bands_from_base
	from delivery.models import StoreDeliverySettings

	if request.method == 'POST':
		form = SignupForm(request.POST)
		if form.is_valid():
			from users.views_verification import (
				_create_user_while_hashing_answers,
				generate_unique_username_with_id,
				_parse_social_links,
			)
			from delivery.distance import reassign_bands_from_base
			from delivery.models import StoreDeliverySettings

			first_name = form.cleaned_data['first_name']
			last_name = form.cleaned_data['last_name']
			raw_password = form.cleaned_data['password1']

			username, account_id = generate_unique_username_with_id(first_name, last_name)
			security_answer_inputs = [
				(int(question_id), form.cleaned_data[f'security_answer_{i}'].strip().lower())
				for i in range(1, 4)
				if (question_id := form.cleaned_data.get(f'security_question_{i}'))
				and form.cleaned_data.get(f'security_answer_{i}')
			]

			user, _ = _create_user_while_hashing_answers(
				security_answer_inputs=security_answer_inputs,
				username=username,
				password=raw_password,
				first_name=first_name,
				last_name=last_name,
				email=form.cleaned_data.get('vendor_email') or '',
				phone=form.cleaned_data.get('vendor_phone') or None,
				account_id=account_id,
				email_verified=True,
				phone_verified=True,
			)

			shop_name = (form.cleaned_data.get('vendor_shop_name') or '').strip()
			social = (form.cleaned_data.get('vendor_social') or '').strip()
			store = Store(
				name=shop_name or f"{first_name} {last_name}",
				owner=user,
				status=StoreStatus.DRAFT,
				contact_email=form.cleaned_data.get('vendor_email') or '',
				contact_phone=form.cleaned_data.get('vendor_phone') or '',
				bank_name=form.cleaned_data['bank_name'].strip(),
				bank_code=(form.cleaned_data.get('bank_code') or '').strip(),
				account_number=form.cleaned_data['account_number'].strip(),
				account_holder_name=form.cleaned_data['account_holder_name'].strip(),
			)
			if social:
				from users.views_verification import _parse_social_links
				store.social_links = _parse_social_links(social)
			store.save()

			StoreMembership.objects.create(
				user=user, store=store, role=StoreMembershipRole.OWNER,
			)

			delivery_settings = StoreDeliverySettings.for_store(store, _skip_recalc=True)
			delivery_settings.base_state = form.cleaned_data['base_state']
			delivery_settings.base_lga = form.cleaned_data['base_lga']
			delivery_settings.base_city = (form.cleaned_data.get('base_city') or '').strip()
			delivery_settings.base_price = form.cleaned_data['base_price']
			delivery_settings.base_price_medium = form.cleaned_data.get('base_price_medium')
			delivery_settings.base_price_large = form.cleaned_data.get('base_price_large')
			delivery_settings.save()
			reassign_bands_from_base(store)

			messages.success(
				request,
				f'Vendor "{store.name}" created as a draft shop. They can log in with '
				f'{username} and the password you set.',
			)
			return redirect('stores_admin:admin_business_owners')
		else:
			messages.error(request, 'Please fix the errors before creating the vendor.')
	else:
		form = SignupForm()

	# Bank list for the payout dropdown (same as the public signup page).
	from django.core.cache import cache
	banks = cache.get('paystack_banks_nigeria')
	if banks is None:
		banks = []
		try:
			from paystack.client import PaystackClient
			from django.conf import settings
			client = PaystackClient(secret_key=settings.PAYSTACK_SECRET)
			banks = client.list_banks() or []
			cache.set('paystack_banks_nigeria', banks, 86400)
		except Exception:
			banks = []

	from users.models import SecurityQuestion
	import json
	from delivery.data_nigeria import NIGERIA_STATES

	return render(request, 'stores/admin/create_vendor.html', {
		'form': form,
		'security_questions': SecurityQuestion.objects.all(),
		'delivery_lgas_json': json.dumps({s: sorted(lgas) for s, lgas in NIGERIA_STATES.items()}),
		'banks': banks,
	})


@superuser_required
@require_POST
def store_set_commission(request, store_slug):
	"""Set this shop's own commission and rebuild its payout if needed.

	Blank clears the override and falls back to the platform rate. When the
	value differs from what the split group was built at, the group is rebuilt
	so the vendor's share on Paystack matches the rate they are billed at
	instead of silently paying the old one.
	"""
	store = get_object_or_404(Store, slug=store_slug)

	raw = (request.POST.get('commission_rate') or '').strip()
	if raw == '':
		store.commission_override = None
	else:
		try:
			rate = Decimal(raw)
			if rate < 0 or rate > 100:
				raise ValueError('out of range')
		except Exception:
			messages.error(request, 'Commission must be a number between 0 and 100.')
			return redirect('stores_admin:admin_store', store.slug)
		# Set ONLY this shop's override. Do NOT call set_commission_rate() here -
		# that writes the platform-wide rate and would change every vendor's
		# commission as a side effect.
		store.commission_override = rate

	save_fields = ['commission_override', 'updated_at']
	store.save(update_fields=save_fields)

	messages.success(
		request,
		f'Commission for {store.name} set to '
		f'{store.commission_override if store.commission_override is not None else "the platform default"}.',
	)

	if not payout_split_enabled():
		return redirect('stores_admin:admin_store', store.slug)

	if store.paystack_split_code and is_split_stale(store):
		try:
			setup_payout(store)
			messages.success(
				request,
				f'{store.name}\'s split group was rebuilt at '
				f'{current_commission_rate_for(store)}%.',
			)
		except PayoutSetupError as exc:
			messages.error(
				request,
				f'Commission saved, but the split group could not be rebuilt: {exc.message}',
			)
	elif not store.paystack_split_code:
		messages.info(
			request,
			'No split group yet, so nothing to rebuild. Use "Set up payout" when you are ready.',
		)

	return redirect('stores_admin:admin_store', store.slug)


@superuser_required
@require_POST
def store_setup_payout(request, store_slug):
	"""Wire the vendor's payout: subaccount, then split group.

	Separated from approval on purpose. Approval is a business decision David can
	make instantly; payout setup talks to Paystack, can be refused, and can
	leave the shop in verification_failed with the reason attached. Running them
	as one action would mean a Paystack outage blocked approvals entirely.
	"""
	store = get_object_or_404(Store, slug=store_slug)

	if not payout_split_enabled():
		messages.warning(
			request,
			'Payouts are not wired (SPLIT_ENABLED is off). '
			'Nothing was sent to Paystack.',
		)
		return redirect('stores_admin:admin_store', store.slug)

	try:
		result = setup_payout(store)
	except PayoutSetupError as exc:
		messages.error(
			request,
			f'Paystack refused this payout: {exc.message}. '
			'The shop is now marked verification failed.',
		)
		return redirect('stores_admin:admin_store', store.slug)

	messages.success(
		request,
		f'{store.name} is verified and public. Vendor share settles to their '
		'subaccount automatically.',
	)
	return redirect('stores_admin:admin_store', store.slug)


@superuser_required
def view_as_vendor(request, store_slug):
	"""See exactly what the vendor sees. Read-only, and never a session switch.

	No permission is granted and no session changes: this renders the vendor's
	own data through the same code the vendor would use, so it cannot drift from
	what they actually get.
	"""
	store = get_object_or_404(Store, slug=store_slug)
	_store_event(request, store, 'admin_viewed_as_vendor')

	summary = ledger_for(store)
	orders = (
		Order.objects.filter(store=store)
		.select_related('store')
		.prefetch_related('items')
		.order_by('-created_at')[:50]
	)
	return render(request, 'stores/admin/view_as_vendor.html', {
		'store': store,
		'entitlement': summary.as_dict(),
		'orders': orders,
		'products': Product.objects.filter(store=store)[:50],
		'read_only': True,
	})


def _store_event(request, store, action):
	"""Record that the platform looked at a shop's data."""
	StoreStatusEvent.objects.create(
		store=store,
		from_status=store.status,
		to_status=store.status,
		actor=request.user if request.user.is_authenticated else None,
		note=action,
	)


@superuser_required
def admin_commission_settings(request):
	"""The one global commission rate."""
	if request.method == 'POST':
		raw = (request.POST.get('commission_rate') or '').strip()
		try:
			rate = set_commission_rate(raw or '0')
		except Exception:
			messages.error(request, 'Commission must be a number between 0 and 100.')
		else:
			messages.success(
				request,
				f'Commission set to {rate}%. Orders placed from now on use this '
				'rate; orders already placed keep the rate they were sold at.',
			)
		return redirect('stores_admin:admin_commission')

	return render(request, 'stores/admin/commission_settings.html', {
		'current_rate': commission_rate(),
	})


# ---------------------------------------------------------------------------
# One shop, one section at a time.
#
# store_drilldown used to answer "everything about this shop" by putting
# customers, products, payments, orders and activity on a single page, each
# truncated by a hard Python slice (:20, :15, :12). Two things were wrong with
# that. A truncated list reads as a complete one - "Recent activity" showing 20
# of 400 events looks the same as one showing all of them - and the reader had
# no way to reach the 21st. So each kind of record now has its own paginated
# screen, reachable from the shop overview, and a row leads to the record.
#
# Scoping rule, unchanged and enforced per view below: every queryset is built
# from THIS shop, and every detail lookup re-filters by shop. A customer id, an
# order id or a payment reference from another shop has to 404, not render.
# ---------------------------------------------------------------------------

SECTIONS = (
	('overview', 'Overview', 'speedometer2'),
	('products', 'Products', 'box-seam'),
	('reviews', 'Reviews', 'star'),
	('customers', 'Customers', 'people'),
	('orders', 'Orders', 'receipt'),
	('payments', 'Payments', 'credit-card'),
	('payouts', 'Payouts', 'cash-stack'),
	('activity', 'Activity', 'clock-history'),
)

PER_PAGE = 20


def _section_counts(store):
	"""Row counts for the section tabs, so the nav can show what is behind it."""
	from orders.models import PaymentTransaction
	from products.models import ProductReview

	orders = Order.objects.filter(store=store)
	return {
		'products': Product.objects.filter(store=store).count(),
		# A review belongs to a product, and a product belongs to a shop, so this
		# is the only way to ask "this shop's reviews".
		'reviews': ProductReview.objects.filter(
			product__store=store).count(),
		# Customers are derived from orders, never from the user table: a
		# platform account that never bought here is not this shop's customer.
		'customers': orders.filter(user__isnull=False).values('user_id').distinct().count(),
		'orders': orders.count(),
		'payments': PaymentTransaction.objects.filter(store=store).count(),
		'payouts': store.payouts.count(),
		'activity': store.status_events.count(),
	}


def _shop_context(request, store, section):
	"""Everything the shop shell needs, whichever section is open."""
	return {
		'store': store,
		'section': section,
		'sections': SECTIONS,
		'section_counts': _section_counts(store),
	}


def _page(request, queryset, per_page=PER_PAGE):
	"""Paginate a shop-scoped queryset with the project's usual page_obj key."""
	from django.core.paginator import Paginator

	return Paginator(queryset, per_page).get_page(request.GET.get('page'))


@superuser_required
def store_products(request, store_slug):
	"""Everything this shop sells."""
	from products.models import Category

	store = get_object_or_404(Store, slug=store_slug)
	_store_event(request, store, 'admin_viewed_store_products')

	products = Product.objects.filter(store=store).select_related('category')

	category = (request.GET.get('category') or '').strip()
	if category:
		products = products.filter(category_id=category)

	query = (request.GET.get('q') or '').strip()
	if query:
		products = products.filter(name__icontains=query)

	context = _shop_context(request, store, 'products')
	context.update({
		'page_obj': _page(request, products),
		'categories': Category.objects.filter(store=store),
		'category': category,
		'query': query,
		'low_stock_count': Product.objects.filter(
			store=store, stock__lte=F('reorder_level')).count(),
	})
	return render(request, 'stores/admin/store_products.html', context)


@superuser_required
def store_reviews(request, store_slug):
	"""Customer reviews of this shop's products."""
	from products.models import ProductReview

	store = get_object_or_404(Store, slug=store_slug)
	_store_event(request, store, 'admin_viewed_store_reviews')

	reviews = (
		ProductReview.objects
		.filter(product__store=store)
		.select_related('product', 'user')
	)

	rating = (request.GET.get('rating') or '').strip()
	if rating in {'1', '2', '3', '4', '5'}:
		reviews = reviews.filter(rating=int(rating))

	context = _shop_context(request, store, 'reviews')
	context.update({
		'page_obj': _page(request, reviews),
		'rating': rating,
		'average': store_products_rating(store),
		'total': ProductReview.objects.filter(product__store=store).count(),
	})
	return render(request, 'stores/admin/store_reviews.html', context)


def store_products_rating(store):
	from django.db.models import Avg as _Avg

	from products.models import ProductReview

	return (
		ProductReview.objects
		.filter(product__store=store)
		.aggregate(v=_Avg('rating'))['v']
	)


@superuser_required
def store_customers(request, store_slug):
	"""The people who bought from this shop, with their spend and history."""
	store = get_object_or_404(Store, slug=store_slug)
	_store_event(request, store, 'admin_viewed_store_customers')

	# One row per customer, built by grouping this shop's orders. Counting from
	# the user table would list every account on the platform.
	rows = (
		Order.objects
		.filter(store=store, user__isnull=False)
		.values('user_id')
		.annotate(
			order_count=Count('id'),
			spend=Sum('total'),
			first_order_at=Min('created_at'),
			last_order_at=Max('created_at'),
		)
		.order_by('-spend', '-last_order_at')
	)

	query = (request.GET.get('q') or '').strip()
	if query:
		# Search has to happen after grouping, on the user table, because the
		# grouped rows carry only a user_id.
		from django.contrib.auth import get_user_model

		User = get_user_model()
		matching = User.objects.filter(
			Q(first_name__icontains=query) | Q(last_name__icontains=query)
			| Q(username__icontains=query) | Q(email__icontains=query)
		).values_list('id', flat=True)
		rows = rows.filter(user_id__in=list(matching))

	page_obj = _page(request, rows)

	# Attach the account to each row here rather than looking it up in the
	# template: one query for the page instead of one per row, and the template
	# stays free of a lookup filter.
	from django.contrib.auth import get_user_model

	people = _user_map(page_obj)
	for row in page_obj.object_list:
		row['user'] = people.get(row['user_id'])

	context = _shop_context(request, store, 'customers')
	context.update({
		'page_obj': page_obj,
		'query': query,
	})
	return render(request, 'stores/admin/store_customers.html', context)


def _user_map(page_obj):
	"""user_id -> CustomUser for the ids on the current page, in one query."""
	from django.contrib.auth import get_user_model

	ids = [row['user_id'] for row in page_obj.object_list]
	if not ids:
		return {}
	User = get_user_model()
	return {u.pk: u for u in User.objects.filter(pk__in=ids)}


@superuser_required
def store_customer_detail(request, store_slug, user_id):
	"""One customer, as this shop knows them.

	The membership check is the whole point of this view. The id in the URL is
	guessable and belongs to the platform's user table, so a customer who only
	ever bought somewhere else would otherwise render here with their email,
	phone and order history. Requiring an order from THIS shop first means that
	request is a 404, not a disclosure.
	"""
	from django.contrib.auth import get_user_model

	store = get_object_or_404(Store, slug=store_slug)
	customer = get_object_or_404(get_user_model(), pk=user_id)

	shop_orders = Order.objects.filter(store=store, user=customer)
	if not shop_orders.exists():
		# Not this shop's customer. Say 404, not "forbidden": confirming the
		# account exists is itself a small leak.
		raise Http404('That customer has not ordered from this shop.')

	_store_event(request, store, 'admin_viewed_store_customer')

	stats = shop_orders.aggregate(
		order_count=Count('id'),
		spend=Sum('total'),
		first_order_at=Min('created_at'),
		last_order_at=Max('created_at'),
	)

	# Everything else they have ordered anywhere, so the operator can see the
	# full relationship rather than only this shop's slice of it.
	other_orders = (
		Order.objects
		.filter(user=customer)
		.exclude(store=store)
		.select_related('store')
	)

	context = _shop_context(request, store, 'customers')
	context.update({
		'customer': customer,
		'stats': stats,
		'orders': shop_orders.select_related('store').prefetch_related('items'),
		'other_order_count': other_orders.count(),
		'other_shops': (
			Order.objects
			.filter(user=customer)
			.values('store__name')
			.annotate(n=Count('id'), spend=Sum('total'))
			.order_by('-spend')
		),
	})
	return render(request, 'stores/admin/store_customer_detail.html', context)


@superuser_required
def store_orders(request, store_slug):
	"""This shop's order book, filterable by status."""
	store = get_object_or_404(Store, slug=store_slug)
	_store_event(request, store, 'admin_viewed_store_orders')

	orders = Order.objects.filter(store=store).select_related('user')

	status = (request.GET.get('status') or '').strip()
	if status:
		orders = orders.filter(status=status)

	query = (request.GET.get('q') or '').strip()
	if query:
		orders = orders.filter(
			Q(number__icontains=query) | Q(full_name__icontains=query)
			| Q(email__icontains=query) | Q(phone__icontains=query)
		)

	context = _shop_context(request, store, 'orders')
	context.update({
		'page_obj': _page(request, orders),
		'status': status,
		'statuses': Order.STATUS_CHOICES,
		'query': query,
		'status_split': {
			row['status']: row['n']
			for row in Order.objects.filter(store=store).values('status').annotate(n=Count('id'))
		},
	})
	return render(request, 'stores/admin/store_orders.html', context)


@superuser_required
def store_order_detail(request, store_slug, order_id):
	"""One order, with its lines. Re-filtered by store, not just by id."""
	store = get_object_or_404(Store, slug=store_slug)
	order = get_object_or_404(
		Order.objects.filter(store=store).select_related('user'),
		pk=order_id,
	)
	_store_event(request, store, 'admin_viewed_store_order')

	context = _shop_context(request, store, 'orders')
	context.update({
		'order': order,
		'items': order.items.select_related('product'),
		# PaymentTransaction.order declares no related_name, so the reverse
		# accessor is the default one.
		'payment': order.paymenttransaction_set.select_related('store').first(),
	})
	return render(request, 'stores/admin/store_order_detail.html', context)


@superuser_required
def store_payments(request, store_slug):
	"""Money actually taken for this shop."""
	from orders.models import PaymentTransaction

	store = get_object_or_404(Store, slug=store_slug)
	_store_event(request, store, 'admin_viewed_store_payments')

	# PaymentTransaction declares no Meta.ordering, and paginating an unordered
	# queryset can repeat a row on page 2 or drop one entirely. Order explicitly.
	payments = (
		PaymentTransaction.objects
		.filter(store=store)
		.select_related('order')
		.order_by('-created_at', '-id')
	)

	status = (request.GET.get('status') or '').strip()
	if status:
		payments = payments.filter(status=status)

	query = (request.GET.get('q') or '').strip()
	if query:
		payments = payments.filter(
			Q(reference__icontains=query) | Q(order__number__icontains=query)
		)

	context = _shop_context(request, store, 'payments')
	context.update({
		'page_obj': _page(request, payments),
		'status': status,
		'query': query,
		'summary': {
			'count': PaymentTransaction.objects.filter(store=store).count(),
			'succeeded': PaymentTransaction.objects.filter(store=store, status='success').count(),
			'pending': PaymentTransaction.objects.filter(store=store, status='pending').count(),
			'failed': PaymentTransaction.objects.filter(store=store, status='failed').count(),
			'succeeded_amount': PaymentTransaction.objects.filter(
				store=store, status='success').aggregate(
				v=Sum('amount'))['v'] or Decimal('0.00'),
		},
	})
	return render(request, 'stores/admin/store_payments.html', context)


@superuser_required
def store_payment_detail(request, store_slug, reference):
	"""One transaction, looked up by its unique reference within this shop."""
	from orders.models import PaymentTransaction

	store = get_object_or_404(Store, slug=store_slug)
	payment = get_object_or_404(
		PaymentTransaction.objects.filter(store=store).select_related('order'),
		reference=reference,
	)
	_store_event(request, store, 'admin_viewed_store_payment')

	context = _shop_context(request, store, 'payments')
	context.update({'payment': payment})
	return render(request, 'stores/admin/store_payment_detail.html', context)


@superuser_required
def store_activity(request, store_slug):
	"""This shop's audit trail, newest first."""
	from stores.templatetags.store_tags import ACTION_LABELS

	store = get_object_or_404(Store, slug=store_slug)
	_store_event(request, store, 'admin_viewed_store_activity')

	events = StoreStatusEvent.objects.filter(store=store).select_related('actor').order_by('-created_at', '-id')

	action = (request.GET.get('type') or '').strip()
	if action:
		events = events.filter(note__icontains=action)

	actions = [
		{'code': code, 'label': label}
		for code, (label, _detail) in ACTION_LABELS.items()
	]

	context = _shop_context(request, store, 'activity')
	context.update({
		'page_obj': _page(request, events, per_page=30),
		'type': action,
		'activity_actions': actions,
	})
	return render(request, 'stores/admin/store_activity.html', context)


@superuser_required
def store_activity_detail(request, store_slug, event_id):
	"""One audit event, in full."""
	from stores.templatetags.store_tags import ACTION_LABELS

	store = get_object_or_404(Store, slug=store_slug)
	event = get_object_or_404(
		StoreStatusEvent.objects.filter(store=store).select_related('actor'),
		pk=event_id,
	)
	_store_event(request, store, 'admin_viewed_store_activity_detail')

	_split = ACTION_LABELS.get(event.note, (event.note, ''))
	context = _shop_context(request, store, 'activity')
	context.update({
		'event': event,
		'action_label': _split[0],
		'action_detail': _split[1],
	})
	return render(request, 'stores/admin/store_activity_detail.html', context)


def _store_coverage_groups(store):
	"""Build vendor delivery coverage groups: state -> LGA -> list of towns.

	Returns a list of dicts:
	[
		{
			'state': 'Ekiti',
			'lgas': [
				{'lga': 'Ado Ekiti', 'towns': [Town, ...], 'all_towns_covered': False},
				...
			]
		},
		...
	]
	"""
	from delivery.models import Town, StoreDeliveryState, StoreTownDelivery

	# States the vendor explicitly delivers to (beyond base state)
	vendor_states = set(
		StoreDeliveryState.objects.filter(store=store, is_active=True
		).values_list('name', flat=True)
	)
	if not vendor_states:
		return []

	# Town IDs the vendor explicitly covers
	vendor_town_ids = set(
		StoreTownDelivery.objects.filter(store=store, is_active=True
		).values_list('town_id', flat=True)
	)

	# All reviewed towns in those states
	towns = Town.objects.filter(
		city__state__in=vendor_states,
		is_active=True,
		is_reviewed=True,
		needs_decision=False,
	).select_related('city', 'lga').order_by(
		'city__state', 'lga__lga', 'city__sort_order', 'sort_order', 'name'
	)

	# Group by state -> lga -> list of towns
	from collections import defaultdict
	state_groups = defaultdict(lambda: defaultdict(list))
	for town in towns:
		state_groups[town.city.state][town.lga.lga].append(town)

	result = []
	for state_name in sorted(vendor_states, key=lambda s: s.lower()):
		lgas = state_groups.get(state_name, {})
		lga_list = []
		for lga_name in sorted(lgas.keys(), key=lambda l: l.lower()):
			lga_towns = lgas[lga_name]
			all_covered = all(t.id in vendor_town_ids for t in lga_towns)
			lga_list.append({
				'lga': lga_name,
				'towns': lga_towns,
				'all_towns_covered': all_covered,
				'covered_count': sum(1 for t in lga_towns if t.id in vendor_town_ids),
				'total_count': len(lga_towns),
			})
		if lga_list:
			result.append({
				'state': state_name,
				'lgas': lga_list,
				'covered_town_count': sum(lg['covered_count'] for lg in lga_list),
				'total_town_count': sum(lg['total_count'] for lg in lga_list),
			})
	return result


@superuser_required
def admin_reconcile_payment(request):
	"""Verify a Paystack reference and reconcile it into our records.

	Paste a Paystack reference (from the Paystack dashboard) to confirm whether
	the payment actually went through. If it did, click "Add to record" to
	automatically create the order (from the customer's cart) + PaymentTransaction
	+ receipt, so nothing has to be done manually.
	"""
	from django.shortcuts import render, redirect
	from django.contrib import messages
	from decimal import Decimal
	from orders.utils import verify_paystack_reference
	from orders.models import PaymentTransaction, Order, OrderItem, Cart, CartItem
	from stores.models import Store
	from django.utils import timezone
	from django.contrib.auth import get_user_model

	User = get_user_model()

	result = None
	error = None
	reference = (request.POST.get('reference') or request.GET.get('reference') or '').strip()
	action = request.POST.get('action', '')

	# Handle "Add to record" action.
	if request.method == 'POST' and action == 'add_to_record' and reference:
		resp = verify_paystack_reference(reference)
		if not resp or not resp.get('status'):
			messages.error(request, 'Paystack did not confirm this reference.')
			return redirect('stores_admin:admin_reconcile_payment')
		data = resp.get('data', {}) or {}
		if data.get('status') != 'success':
			messages.error(request, 'Payment was not successful at Paystack.')
			return redirect('stores_admin:admin_reconcile_payment')
		metadata = data.get('metadata') or {}

		amount_kobo = int(data.get('amount', 0) or 0)
		amount = (Decimal(amount_kobo) / Decimal('100')).quantize(Decimal('0.01'))
		currency = (data.get('currency') or 'NGN').upper()
		channel = data.get('channel') or (data.get('authorization') or {}).get('channel') or ''
		customer = data.get('customer') or {}
		email = (customer.get('email') or '').strip().lower()

		existing_pt = PaymentTransaction.objects.filter(reference=reference).first()
		existing_order = existing_pt.order if (existing_pt and existing_pt.order) else None

		# Auto-trace the store (no manual dropdown).
		user = User.objects.filter(email__iexact=email).first() if email else None
		store = None
		store_id = (metadata.get('store_id') if isinstance(metadata, dict) else None)
		if not store_id and user:
			cart = Cart.objects.filter(user=user).order_by('-updated_at').first()
			if cart and cart.store_id:
				store_id = cart.store_id
		if not store_id and existing_pt and existing_pt.store_id:
			store_id = existing_pt.store_id
		if not store_id and user:
			from stores.models import StoreMembership
			mem = StoreMembership.objects.filter(user=user).select_related('store').first()
			if mem:
				store_id = mem.store_id
		if store_id:
			store = Store.objects.filter(pk=store_id).first()
		if store is None:
			from stores.utils import get_default_store
			store = get_default_store()

		# If an order already exists but is on the wrong store, reassign it.
		if existing_order is not None and store is not None and existing_order.store_id != store.pk:
			existing_order.store = store
			existing_order.save(update_fields=['store'])
			if existing_pt:
				existing_pt.store = store
				existing_pt.save(update_fields=['store'])
			messages.success(request, f'Order {existing_order.number} reassigned to {store.name}.')
			return redirect('stores_admin:admin_reconcile_payment')
		if existing_pt and existing_pt.order:
			messages.info(request, 'This reference already has an order. Nothing to do.')
			return redirect('stores_admin:admin_reconcile_payment')

		# Create the order for the paid amount.
		try:
			order = Order.objects.create(
				store=store,
				user=user if (user and user.is_authenticated) else None,
				full_name=(user.get_full_name() if user else '') or (user.username if user else ''),
				email=email,
				total=amount,
				delivery_fee=Decimal('0.00'),
				status='Processing',
				payment_method='paystack',
				delivery_address='Reconciled from Paystack',
			)
		except Exception as exc:
			messages.error(request, f'Order creation failed: {exc}')
			return redirect('stores_admin:admin_reconcile_payment')

		# Create or link PaymentTransaction.
		if existing_pt:
			existing_pt.order = order
			existing_pt.store = store
			existing_pt.status = 'success'
			existing_pt.amount = amount
			existing_pt.save()
		else:
			PaymentTransaction.objects.create(
				reference=reference,
				store=store,
				order=order,
				amount=amount,
				currency=currency,
				status='success',
				payment_method=channel,
				raw_response=data,
			)

		messages.success(request, f'Payment recorded. Order created: {order.number}.')
		return redirect('stores_admin:admin_reconcile_payment')
		return redirect('stores_admin:admin_reconcile_payment')

	# Verify (default POST action).
	if request.method == 'POST' and reference:
		resp = verify_paystack_reference(reference)
		if not resp or not resp.get('status'):
			error = 'Paystack did not confirm this reference. It may be invalid or the payment did not succeed.'
		else:
			data = resp.get('data', {}) or {}
			status = data.get('status', '')
			amount_kobo = int(data.get('amount', 0) or 0)
			amount = (Decimal(amount_kobo) / Decimal('100')).quantize(Decimal('0.01'))
			currency = (data.get('currency') or 'NGN').upper()
			channel = data.get('channel') or (data.get('authorization') or {}).get('channel') or ''
			customer = data.get('customer') or {}
			email = customer.get('email') or ''
			paid_at = data.get('paid_at') or data.get('created_at') or ''
			metadata = data.get('metadata') or {}

			existing_pt = PaymentTransaction.objects.filter(reference=reference).first()
			existing_order = existing_pt.order if (existing_pt and existing_pt.order) else None

			# Auto-trace the store from the payment: prefer metadata, then the
			# customer's cart (which still holds the shop), then an existing
			# PaymentTransaction. Falls back to None (manual selection).
			auto_store = None
			store_id = (metadata.get('store_id') if isinstance(metadata, dict) else None)
			if store_id:
				auto_store = Store.objects.filter(pk=store_id).first()
			if auto_store is None and email:
				u = User.objects.filter(email__iexact=email).first()
				if u:
					cart = Cart.objects.filter(user=u).order_by('-updated_at').first()
					if cart and cart.store_id:
						auto_store = cart.store
			if auto_store is None and existing_pt and existing_pt.store_id:
				auto_store = existing_pt.store
			# Last resort: stores where this customer is a member/owner.
			if auto_store is None and email:
				u = User.objects.filter(email__iexact=email).first()
				if u:
					from stores.models import StoreMembership
					mem = StoreMembership.objects.filter(user=u).select_related('store').first()
					if mem:
						auto_store = mem.store

			all_stores = list(Store.objects.order_by('name').values('pk', 'name', 'slug'))
			result = {
				'reference': reference,
				'status': status,
				'amount': amount,
				'currency': currency,
				'channel': channel,
				'email': email,
				'paid_at': paid_at,
				'existing_pt': existing_pt,
				'existing_order': existing_order,
				'all_stores': all_stores,
				'auto_store_pk': (auto_store.pk if auto_store else None),
				'auto_store_name': (auto_store.name if auto_store else None),
				'default_store_pk': (auto_store.pk if auto_store else (existing_pt.store_id if existing_pt else None)),
			}

	return render(request, 'stores/admin/reconcile_payment.html', {
		'reference': reference,
		'result': result,
		'error': error,
	})