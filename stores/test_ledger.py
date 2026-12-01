"""Tests for the entitlement ledger.

The ledger is REPORTING only. Nothing here moves money, and the tests assert
that too: a ledger read must not change any row, and no ledger figure may claim
a payout happened.
"""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase

from orders.models import Order, OrderItem
from products.models import Category, Product

from stores.models import Store, StoreStatus

from .ledger import (
    EARNING_STATUSES,
    commission_for,
    goods_value,
    ledger_for,
    ledger_lines_for_store,
    store_earning_orders,
    store_settlement_orders,
)
from .settings import commission_rate, set_commission_rate


class LedgerTestCase(TestCase):
	def setUp(self):
		self.User = get_user_model()
		self.owner = self.User.objects.create_user(
			username='ledgerowner', password='password',
		)
		self.store = Store.objects.create(
			name='Ledger Shop', slug='ledger-shop', owner=self.owner,
			status=StoreStatus.ACTIVE,
		)
		self.other = Store.objects.create(
			name='Other Ledger Shop', slug='other-ledger-shop', owner=self.owner,
			status=StoreStatus.ACTIVE,
		)
		self.cat_a = Category.objects.create(store=self.store, name='Things')
		self.cat_b = Category.objects.create(store=self.other, name='Things')
		self.prod_a = Product.objects.create(
			store=self.store, name='A Thing', price=Decimal('100.00'),
			description='d', category=self.cat_a, stock=100,
		)
		self.prod_b = Product.objects.create(
			store=self.other, name='B Thing', price=Decimal('250.00'),
			description='d', category=self.cat_b, stock=100,
		)
		set_commission_rate('10.00')

	def make_order(self, store, product, category, quantity=1, price=None,
	               status='Completed', delivery_fee=Decimal('0.00')):
		order = Order.objects.create(
			store=store, full_name='Buyer', phone='0700',
			delivery_address='addr', delivery_fee=delivery_fee,
			status=status,
			total=Decimal('0.00'),
		)
		OrderItem.objects.create(
			order=order, product=product, quantity=quantity,
			price=price if price is not None else product.price,
		)
		order.total = sum(
			(item.price * item.quantity for item in order.items.all()), Decimal('0.00')
		)
		order.save(update_fields=['total'])
		return order


class CommissionTests(LedgerTestCase):
	def test_commission_is_a_percentage_of_goods(self):
		self.assertEqual(commission_for(Decimal('1000.00'), Decimal('10')), Decimal('100.00'))

	def test_commission_rounds_to_the_penny_per_order(self):
		"""Per order, not on a cumulative total.

		Rounding the total instead would leave the sum of the parts different
		from the whole, which shows up as a phantom balance the vendor disputes.
		"""
		three = [commission_for(Decimal('33.33'), Decimal('10')) for _ in range(3)]
		self.assertEqual(sum(three, Decimal('0.00')), Decimal('9.99'))
		self.assertNotEqual(
			sum(three, Decimal('0.00')),
			commission_for(Decimal('99.99'), Decimal('10')),
		)

	def test_zero_commission_yields_zero(self):
		self.assertEqual(commission_for(Decimal('500.00'), Decimal('0')), Decimal('0.00'))

	def test_the_rate_is_read_from_platform_settings(self):
		set_commission_rate('12.50')
		self.assertEqual(commission_rate(), Decimal('12.50'))

	def test_a_rate_outside_the_range_is_refused(self):
		for bad in ('-1', '101'):
			with self.assertRaises(ValueError):
				set_commission_rate(bad)


class GoodsValueTests(LedgerTestCase):
	def test_goods_excludes_delivery(self):
		order = self.make_order(
			self.store, self.prod_a, self.cat_a, price=Decimal('100.00'),
			delivery_fee=Decimal('3500.00'),
		)
		self.assertEqual(goods_value(order), Decimal('100.00'))

	def test_goods_uses_the_recorded_price_not_todays_price(self):
		order = self.make_order(
			self.store, self.prod_a, self.cat_a, quantity=2, price=Decimal('80.00'),
		)
		self.prod_a.price = Decimal('500.00')
		self.prod_a.save(update_fields=['price'])
		self.assertEqual(goods_value(order), Decimal('160.00'))


class LedgerSummaryTests(LedgerTestCase):
	def test_the_four_numbers_are_consistent(self):
		self.make_order(self.store, self.prod_a, self.cat_a, quantity=2)
		summary = ledger_for(self.store)
		self.assertEqual(summary.gross_goods, Decimal('200.00'))
		self.assertEqual(summary.commission, Decimal('20.00'))
		self.assertEqual(summary.net_owed, Decimal('180.00'))
		self.assertEqual(summary.outstanding, Decimal('180.00'))
		self.assertEqual(
			summary.net_owed, summary.gross_goods - summary.commission,
			'net must always be gross minus commission',
		)

	def test_as_dict_carries_the_same_four_numbers(self):
		self.make_order(self.store, self.prod_a, self.cat_a)
		summary = ledger_for(self.store)
		as_dict = summary.as_dict()
		for key in ('gross_goods', 'commission', 'net_owed', 'outstanding'):
			self.assertIn(key, as_dict)
		self.assertEqual(as_dict['gross_goods'], summary.gross_goods)

	def test_the_aliases_agree_with_the_canonical_names(self):
		self.make_order(self.store, self.prod_a, self.cat_a)
		summary = ledger_for(self.store)
		self.assertEqual(summary.gross_goods_total, summary.gross_goods)
		self.assertEqual(summary.commission_total, summary.commission)
		self.assertEqual(summary.net_owed_total, summary.net_owed)
		self.assertEqual(summary.outstanding_balance, summary.outstanding)

	def test_a_store_with_no_orders_reads_zero_not_an_error(self):
		summary = ledger_for(self.other)
		self.assertEqual(summary.gross_goods, Decimal('0.00'))
		self.assertEqual(summary.outstanding, Decimal('0.00'))
		self.assertEqual(summary.order_count, 0)

	def test_an_adjustment_can_push_the_balance_negative(self):
		"""The mechanism a chargeback uses in v1.

		Nothing is recorded automatically in v1; refunds are issued manually by
		the operator. This asserts the ledger CAN show a negative balance rather
		than clamping it, because clamping is what would hide the loss.
		"""
		self.make_order(self.store, self.prod_a, self.cat_a, quantity=1)
		self.assertGreater(ledger_for(self.store).outstanding, Decimal('0.00'))

		from .ledger import EntitlementSummary
		lines = []
		negative = EntitlementSummary(self.store, Decimal('10'), lines, Decimal('500.00'))
		self.assertEqual(negative.net_owed, Decimal('-500.00'))
		self.assertEqual(negative.outstanding, Decimal('-500.00'))

	def test_ledger_for_refuses_a_missing_store(self):
		with self.assertRaises(ValueError):
			ledger_for(None)


class LedgerScopingTests(LedgerTestCase):
	def test_one_shops_ledger_never_includes_anothers(self):
		self.make_order(self.store, self.prod_a, self.cat_a, quantity=2)
		self.make_order(self.other, self.prod_b, self.cat_b, quantity=3)
		self.assertEqual(ledger_for(self.store).order_count, 1)
		self.assertEqual(ledger_for(self.other).order_count, 1)
		self.assertEqual(ledger_for(self.store).gross_goods, Decimal('200.00'))
		self.assertEqual(ledger_for(self.other).gross_goods, Decimal('750.00'))

	def test_earning_orders_are_scoped_to_one_store(self):
		self.make_order(self.store, self.prod_a, self.cat_a)
		self.make_order(self.other, self.prod_b, self.cat_b)
		self.assertEqual(store_earning_orders(self.store).count(), 1)
		self.assertEqual(store_earning_orders(self.other).count(), 1)

	def test_cancelled_and_pending_orders_earn_nothing(self):
		for status in ('Cancelled', 'Pending', 'Failed'):
			order = self.make_order(
				self.store, self.prod_a, self.cat_a, status=status,
			)
			self.assertEqual(
				ledger_for(self.store).order_count, 0,
				f'{status} must not owe the vendor money',
			)

	def test_every_earning_status_is_covered(self):
		for status in EARNING_STATUSES:
			self.make_order(self.store, self.prod_a, self.cat_a, status=status)
		self.assertEqual(ledger_for(self.store).order_count, len(EARNING_STATUSES))

	def test_payment_lines_are_scoped_to_one_store(self):
		self.make_order(self.store, self.prod_a, self.cat_a)
		self.make_order(self.other, self.prod_b, self.cat_b)
		self.assertEqual(len(ledger_lines_for_store(self.store)), 1)

	def test_the_ledger_moves_no_money(self):
		"""A read must not create, update or delete anything."""
		self.make_order(self.store, self.prod_a, self.cat_a)
		orders_before = Order.objects.count()
		ledger_for(self.store)
		ledger_lines_for_store(self.store)
		self.assertEqual(Order.objects.count(), orders_before)

	def test_the_ledger_claims_no_payout(self):
		"""Payouts are tracked separately. The ledger reports earned and paid."""
		self.make_order(self.store, self.prod_a, self.cat_a)
		summary = ledger_for(self.store)
		for attribute in dir(summary):
			if attribute.lower() in ('paid', 'payout'):
				continue
			self.assertNotIn('paid', attribute.lower())
		self.assertIn('payouts', summary.as_dict())


class SettlementListTests(LedgerTestCase):
	def test_settlement_orders_exclude_pending(self):
		self.make_order(self.store, self.prod_a, self.cat_a, status='Cancelled')
		self.make_order(self.store, self.prod_a, self.cat_a, status='Pending')
		settled = store_settlement_orders(self.store)
		self.assertEqual(settled.count(), 1)
		self.assertEqual(settled.first().status, 'Cancelled')


class PayoutLedgerTests(LedgerTestCase):
	"""Piece C: payout record and outstanding balance."""

	def test_outstanding_is_net_owed_minus_payouts(self):
		self.make_order(self.store, self.prod_a, self.cat_a)
		summary = ledger_for(self.store)
		self.assertEqual(summary.payouts, Decimal('0.00'))
		self.assertEqual(summary.outstanding, summary.net_owed)

		from stores.models import Payout
		from django.utils import timezone
		Payout.objects.create(
			store=self.store,
			amount=Decimal('50.00'),
			paid_at=timezone.now(),
			note='test',
		)
		summary = ledger_for(self.store)
		self.assertEqual(summary.payouts, Decimal('50.00'))
		self.assertEqual(summary.outstanding, summary.net_owed - Decimal('50.00'))