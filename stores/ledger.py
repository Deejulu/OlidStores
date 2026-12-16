"""The entitlement ledger: what each vendor is owed, and nothing more.

Four numbers, defined ONCE here and used identically on the vendor dashboard,
the admin drill-down and any future reserve model:

    gross_goods      what the vendor sold, excluding delivery
    commission       the platform's share of gross_goods
    net_owed         gross_goods - commission
    outstanding      net_owed still unsettled, and MAY BE NEGATIVE

Money does not move. Under split rails the vendor's share settles to their own
bank account automatically, so there is no "payout" step here and no state that
claims one happened. This is REPORTING.

Why a balance is allowed to go negative: the platform is merchant of record for
every chargeback, and under split rails the vendor's money has usually already
left by the time one arrives. With no reserve and no clawback rail in v1, the
only honest mechanism is an honest negative number on the vendor's own
dashboard, agreed in their terms.

"gross_goods excludes delivery" is not a rounding decision. Paystack splits a
percentage of the TRANSACTION TOTAL, which would include delivery. Splitting
goods only and keeping delivery fees platform-side is what makes a single
uniform commission percentage work, and it is why settlement never depends on
where the customer happens to live.

The four numbers are deliberately computed in one function so the vendor and the
admin can never disagree about them.
"""

from decimal import Decimal

from django.db.models import Sum

from orders.models import Order

ZERO = Decimal('0.00')

#: Order statuses that represent a completed sale and therefore owe the vendor
#: money. Cancelled and refunded-away sales do not. Anything not listed here is
#: excluded rather than included, so a new status is inert until it is
#: deliberately added rather than silently paying out.
EARNING_STATUSES = ('Processing', 'Shipped', 'Delivered', 'Completed', 'Confirmed')


class EntitlementLine:
	"""One order's contribution to a vendor's entitlement."""

	def __init__(self, order, gross_goods, commission, net_owed):
		self.order = order
		self.gross_goods = gross_goods
		self.commission = commission
		self.net_owed = net_owed

	def __repr__(self):
		return f'<EntitlementLine {self.order.number} net={self.net_owed}>'


class EntitlementSummary:
	"""A vendor's position, and the per-order lines behind it."""

	def __init__(self, store, commission_rate, lines, adjustments=ZERO, refunds=ZERO, payouts=ZERO):
		self.store = store
		self.commission_rate = commission_rate

		self.gross_goods = sum((line.gross_goods for line in lines), ZERO)
		self.commission = sum((line.commission for line in lines), ZERO)
		self.refunds = refunds
		self.adjustments = adjustments
		self.payouts = payouts
		self.net_owed = (
			sum((line.net_owed for line in lines), ZERO) - adjustments - refunds
		)
		self.outstanding = self.net_owed - payouts

		# Kept as aliases so a caller cannot accidentally read net_owed and call
		# it outstanding, or the reverse. They are equal by construction today;
		# they are separate names because they will not always be.
		self.gross_goods_total = self.gross_goods
		self.commission_total = self.commission
		self.net_owed_total = self.net_owed
		self.outstanding_balance = self.outstanding

		self.lines = lines
		self.order_count = len(lines)

	def as_dict(self):
		"""The four numbers, as the single definition every surface uses."""
		return {
			'gross_goods': self.gross_goods,
			'commission': self.commission,
			'net_owed': self.net_owed,
			'outstanding': self.outstanding,
			'commission_rate': self.commission_rate,
			'order_count': self.order_count,
			'adjustments': self.adjustments,
			'refunds': self.refunds,
			'payouts': self.payouts,
		}

	def __repr__(self):
		return (
			f'<EntitlementSummary {self.store} gross={self.gross_goods} '
			'commission={self.commission} net={self.net_owed} '
			'outstanding={self.outstanding}>'
		)


def effective_rate_for_order(order, fallback=None):
	"""The commission rate that actually applied to this order.

	An order records the rate it was placed under. Reading the live setting for
	an order that already carries a snapshot means changing the rate silently
	rewrites commission on sales that have already happened, and a refund then
	reverses on a ratio that was never charged - which is how a vendor ends up
	with a balance nobody can explain.

	Orders placed before the snapshot existed have none. Those fall back to the
	live rate. That is a real gap, not an oversight: the historical rate was
	never recorded, so it cannot be recovered. The backfill stamps them with the
	rate current at migration time, which freezes them rather than leaving them
	to drift.
	"""
	snapshot = getattr(order, 'commission_rate_snapshot', None)
	if snapshot is not None:
		return Decimal(snapshot)
	if fallback is not None:
		return Decimal(fallback)
	return current_commission_rate()


def commission_for(gross_goods, commission_rate):
	"""The platform's share of one order's goods value.

	Rounded to the penny per order rather than on a cumulative total, so the sum
	of the parts always equals the whole. A cumulative rounding difference
		showing up as a phantom balance is exactly the kind of thing a vendor
		disputes.
	"""
	if not commission_rate:
		return ZERO
	rate = Decimal(commission_rate) / Decimal('100')
	return (Decimal(gross_goods) * rate).quantize(Decimal('0.01'), rounding='ROUND_HALF_UP')


def goods_value(order):
	"""What a vendor sold on one order: items only, never delivery.

	Taken from the recorded order items rather than recomputed from today's
	product prices, so a later price change cannot rewrite history.
	"""
	total = sum(
		(item.price * item.quantity for item in order.items.all()),
		ZERO,
	)
	return total.quantize(Decimal('0.01'))


def order_entitlement(order, commission_rate=None):
	"""One order's entitlement line, on the rate that sale actually paid.

	`commission_rate` is now only a fallback for orders with no snapshot; the
	per-order rate wins whenever the order carries one.
	"""
	rate = effective_rate_for_order(order, commission_rate)
	gross = goods_value(order)
	commission = commission_for(gross, rate)
	return EntitlementLine(
		order=order,
		gross_goods=gross,
		commission=commission,
		net_owed=(gross - commission).quantize(Decimal('0.01')),
	)


def store_adjustments(store):
	"""Total positive manual adjustments recorded against this shop."""
	from .models import StoreAdjustment

	return (
		StoreAdjustment.objects
		.filter(store=store)
		.aggregate(total=Sum('amount'))['total']
		or ZERO
	)


def store_refund_total(store):
	"""What refunds have taken back off this vendor, as one number.

	Summed from the Refund rows rather than recomputed, because each row already
	carries the split that applied when it was issued.
	"""
	from .models import Refund

	return (
		Refund.objects
		.filter(store=store)
		.aggregate(total=Sum('vendor_share'))['total'] or ZERO
	)


def store_payout_total(store):
	"""What has actually been paid out to this vendor."""
	from .models import Payout

	return (
		Payout.objects
		.filter(store=store)
		.aggregate(total=Sum('amount'))['total'] or ZERO
	)


def split_refund(amount, order, commission_rate=None):
	"""Work out a refund's split, and return it.

	Delivery is the wrinkle. Commission is charged on goods and never on
	delivery, so returning a customer's delivery fee costs the platform that fee
	and nothing else.

	WHICH PART OF A REFUND IS DELIVERY IS A CONVENTION, and this is it:
	delivery is treated as returned FIRST, up to the delivery fee on that order,
	because no commission was ever taken on it. So a refund that is smaller than
	the delivery fee comes entirely out of the platform's pocket, and anything
	above it carries the normal split. The alternative - pro-rating across goods
	and delivery - would claw a vendor share back out of money the vendor never
	earned commission on.

	The rate used is the one recorded on the order, not the live setting, so a
	refund reverses on the ratio that was actually charged on that sale. The
	caller may pass `commission_rate`, but it is only a fallback for orders that
	carry no snapshot.
	"""
	amount = Decimal(amount).quantize(Decimal('0.01'))
	goods = goods_value(order)
	rate = effective_rate_for_order(order, commission_rate)

	# The part of THIS refund that is delivery: at most the order's delivery fee,
	# and at most the refund itself.
	delivery_part = min(max(Decimal(order.delivery_fee or 0), ZERO), amount)
	goods_part = min(amount - delivery_part, goods)

	vendor_share = (goods_part * (Decimal(100) - rate) / Decimal(100))
	vendor_share = vendor_share.quantize(Decimal('0.01'), rounding='ROUND_HALF_UP')
	commission = (goods_part * rate / Decimal(100)).quantize(
		Decimal('0.01'), rounding='ROUND_HALF_UP',
	)
	return {
		'amount': amount,
		'goods_amount': goods_part,
		'commission_rate': rate,
		'vendor_share': vendor_share,
		'platform_commission': commission,
	}


def ledger_for(store, commission_rate=None):
	"""Every earning line for one store, plus the four numbers.

	Scoped by the caller's own store argument, never by whatever is on the
	request, so this cannot be pointed at another vendor by accident.
	"""
	if store is None:
		raise ValueError('ledger_for() needs an explicit store.')
	if commission_rate is None:
		# Per-vendor override first, platform rate as the default.
		commission_rate = current_commission_rate_for(store)

	orders = (
		Order.objects
		.filter(store=store, status__in=EARNING_STATUSES)
		.prefetch_related('items')
		.order_by('created_at')
	)
	lines = [order_entitlement(order, commission_rate) for order in orders]
	return EntitlementSummary(
		store,
		commission_rate,
		lines,
		store_adjustments(store),
		store_refund_total(store),
		store_payout_total(store),
	)


def current_commission_rate():
	"""The single global commission percentage, from admin settings.

	Falls back to 0 rather than raising, so a missing setting shows an honest
	zero on the dashboard instead of a 500 on a vendor's payments page.
	"""
	from .settings import commission_rate
	return commission_rate()


def current_commission_rate_for(store):
	"""The rate that applies to one store: its override, else the platform rate.

	Used by ledgers and payouts so a shop billed at 7% is settled at 7% even
	while another vendor sits on the platform default.
	"""
	from .settings import rate_for
	return rate_for(store)


def ledger_lines_for_store(store, commission_rate=None, limit=None):
	"""Just the lines, for a payments table."""
	summary = ledger_for(store, commission_rate)
	lines = summary.lines
	if limit:
		lines = lines[-limit:]
	return list(reversed(lines))


def store_earning_orders(store):
	"""Orders that owe the vendor money, newest first."""
	return (
		Order.objects
		.filter(store=store, status__in=EARNING_STATUSES)
		.prefetch_related('items')
		.order_by('-created_at')
	)


def store_settlement_orders(store):
	"""Cancelled and refunded orders, which reduce what is owed."""
	return (
		Order.objects
		.filter(store=store)
		.exclude(status__in=EARNING_STATUSES)
		.exclude(status__in=('Pending',))
		.order_by('-created_at')
	)