"""Stage 0a: an order must keep the commission rate it was actually sold at.

Before this, `stores.ledger` read the live platform rate for every
calculation, so changing the rate in admin silently rewrote commission on
sales that had already happened - and a refund would reverse on a ratio that
was never charged.
"""

from decimal import Decimal

from django.test import TestCase

from orders.models import Cart, CartItem, Order
from orders.services import place_order_group
from products.models import Category, Product
from stores.ledger import (
	commission_for,
	effective_rate_for_order,
	goods_value,
	ledger_for,
	split_refund,
)
from stores.models import Store
from stores.settings import set_commission_rate
from stores.utils import get_default_store


class CommissionSnapshotTests(TestCase):
	def setUp(self):
		self.store = get_default_store()
		self.category = Category.objects.create(
			store=self.store,
			name='Snapshots',
			slug='snapshots',
		)
		self.product = Product.objects.create(
			store=self.store,
			category=self.category,
			name='Snapshot Widget',
			slug='snapshot-widget-%s' % self._uid(),
			price=Decimal('10000.00'),
			stock=50,
			is_editable=True,
		)

	@staticmethod
	def _uid():
		import uuid
		return uuid.uuid4().hex[:8]

	def _place(self, price=Decimal('10000.00'), qty=1, delivery=Decimal('0.00')):
		"""Create a real order through the real service, from a real CartItem."""
		item = CartItem.objects.create(
			cart=Cart.objects.create(),
			product=self.product,
			quantity=qty,
			price=price,
		)
		return place_order_group(
			items=[item],
			payment_method='paystack',
			status='Processing',
			store=self.store,
			full_name='Snapshot Buyer',
			phone='08000000000',
			email='snap@example.com',
			delivery_address='Somewhere',
			delivery_fee=delivery,
			reserve_stock=False,
			unit_prices=[price],
		)

	# --- the snapshot is written ------------------------------------------

	def test_new_order_records_the_rate_in_force_at_sale_time(self):
		set_commission_rate('10')
		order = self._place()
		self.assertEqual(order.commission_rate_snapshot, Decimal('10.00'))

	def test_snapshot_follows_the_rate_at_the_moment_of_sale(self):
		set_commission_rate('7.5')
		order = self._place()
		self.assertEqual(order.commission_rate_snapshot, Decimal('7.50'))

	# --- the snapshot wins over the live rate -----------------------------

	def test_changing_the_rate_does_not_rewrite_a_past_sale(self):
		set_commission_rate('10')
		order = self._place(price=Decimal('10000.00'))

		line_before = effective_rate_for_order(order)
		self.assertEqual(line_before, Decimal('10.00'))

		# The operator changes the rate. The old sale must not move.
		set_commission_rate('25')

		self.assertEqual(effective_rate_for_order(order), Decimal('10.00'))

		gross = goods_value(order)
		self.assertEqual(gross, Decimal('10000.00'))
		self.assertEqual(
			commission_for(gross, effective_rate_for_order(order)),
			Decimal('1000.00'),  # 10% of 10,000 - not 25% (2,500.00)
		)

	def test_ledger_reports_the_old_rate_for_orders_placed_under_it(self):
		set_commission_rate('10')
		self._place(price=Decimal('10000.00'))

		set_commission_rate('25')

		summary = ledger_for(self.store)
		self.assertEqual(summary.commission, Decimal('1000.00'))

	def test_a_new_sale_after_the_change_uses_the_new_rate(self):
		set_commission_rate('10')
		self._place(price=Decimal('10000.00'))

		set_commission_rate('25')
		self._place(price=Decimal('10000.00'))

		summary = ledger_for(self.store)
		# 1000.00 from the first sale + 2500.00 from the second.
		self.assertEqual(summary.commission, Decimal('3500.00'))

	# --- the refund path, which is where this matters most ----------------

	def test_refund_reverses_on_the_rate_the_sale_was_charged_at(self):
		set_commission_rate('10')
		order = self._place(price=Decimal('10000.00'))

		set_commission_rate('25')

		split = split_refund(Decimal('10000.00'), order, commission_rate=None)

		self.assertEqual(split['commission_rate'], Decimal('10.00'))
		self.assertEqual(split['platform_commission'], Decimal('1000.00'))
		self.assertEqual(split['vendor_share'], Decimal('9000.00'))

	def test_refund_still_honours_an_explicit_rate_when_there_is_no_snapshot(self):
		# Pre-Stage-0a order: no snapshot recorded. The caller's rate is the
		# only thing available, so it must still be honoured.
		set_commission_rate('10')
		order = self._place(price=Decimal('10000.00'))
		Order.objects.filter(pk=order.pk).update(commission_rate_snapshot=None)

		set_commission_rate('25')
		split = split_refund(Decimal('10000.00'), order, commission_rate=Decimal('10.00'))
		self.assertEqual(split['commission_rate'], Decimal('10.00'))

	# --- delivery is still never commissioned -----------------------------

	def test_delivery_is_never_commissioned_at_any_rate(self):
		set_commission_rate('20')
		order = self._place(price=Decimal('10000.00'), delivery=Decimal('3000.00'))

		# A refund below the delivery fee comes entirely out of the platform:
		# no commission was ever taken on delivery.
		split = split_refund(Decimal('3000.00'), order)
		self.assertEqual(split['goods_amount'], Decimal('0.00'))
		self.assertEqual(split['platform_commission'], Decimal('0.00'))
		self.assertEqual(split['vendor_share'], Decimal('0.00'))

		# Above the delivery fee, it carries the sale's own rate.
		split = split_refund(Decimal('8000.00'), order)
		self.assertEqual(split['goods_amount'], Decimal('5000.00'))
		self.assertEqual(split['platform_commission'], Decimal('1000.00'))
		self.assertEqual(split['vendor_share'], Decimal('4000.00'))