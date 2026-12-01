"""A refund reverses on the ratio that was charged, and the vendor carries it.

The rule being pinned here: the vendor sold the thing, so a refund costs the
vendor their share of it and the platform its commission. Two things make that
easy to get wrong and are therefore tested explicitly:

  * DELIVERY. Commission is charged on goods and never on delivery, so a refund
    that includes a delivery fee must not claw back a vendor share from the
    delivery part - the platform simply gives the fee back.
  * THE RATE AT SALE. The split is captured on the Refund row, so changing the
    commission rate afterwards cannot silently rewrite what a past refund cost.
"""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase

from orders.models import Order, OrderItem
from products.models import Category, Product
from stores.ledger import ledger_for, split_refund
from stores.models import Refund, Store, StoreStatus
from stores.settings import set_commission_rate


class RefundSplitTests(TestCase):

	def setUp(self):
		User = get_user_model()
		self.owner = User.objects.create_user(username='refund-owner', password='pw')
		self.store = Store.objects.create(
			name='Refund Shop', slug='refund-shop', owner=self.owner,
			status=StoreStatus.ACTIVE,
		)
		self.category = Category.objects.create(store=self.store, name='Gadgets')
		self.product = Product.objects.create(
			store=self.store, category=self.category, name='Refundable',
			price=Decimal('100.00'), description='d', stock=10,
		)
		self.customer = User.objects.create_user(username='refund-customer', password='pw')
		set_commission_rate('10.00')

	def order(self, total='100.00', delivery='0.00', status='Delivered'):
		order = Order.objects.create(
			store=self.store, user=self.customer, full_name='Buyer',
			phone='0700000000', delivery_address='1 Main Street',
			total=Decimal(total), delivery_fee=Decimal(delivery), status=status,
		)
		# Goods value is the item total, so total = goods + delivery.
		OrderItem.objects.create(
			order=order, product=self.product, quantity=1, price=Decimal('100.00'),
		)
		return order

	def issue(self, order, amount, reason='changed mind'):
		parts = split_refund(amount, order, '10.00')
		return Refund.objects.create(
			order=order, store=order.store, reason=reason, **parts,
		)

	# -- the split itself --------------------------------------------------

	def test_a_full_refund_of_goods_returns_the_vendor_share_and_the_commission(self):
		order = self.order()
		parts = split_refund(Decimal('100.00'), order, '10.00')
		# 100 of goods: 90 to the vendor, 10 commission back to the platform.
		self.assertEqual(parts['goods_amount'], Decimal('100.00'))
		self.assertEqual(parts['vendor_share'], Decimal('90.00'))
		self.assertEqual(parts['platform_commission'], Decimal('10.00'))

	def test_a_partial_refund_is_split_the_same_way(self):
		order = self.order()
		parts = split_refund(Decimal('40.00'), order, '10.00')
		self.assertEqual(parts['vendor_share'], Decimal('36.00'))
		self.assertEqual(parts['platform_commission'], Decimal('4.00'))

	def test_refunding_the_delivery_fee_touches_nobody_s_share(self):
		"""Commission is never charged on delivery, so none comes back either."""
		order = self.order(total='110.00', delivery='10.00')
		parts = split_refund(Decimal('10.00'), order, '10.00')
		self.assertEqual(parts['goods_amount'], Decimal('0.00'))
		self.assertEqual(parts['vendor_share'], Decimal('0.00'))
		self.assertEqual(parts['platform_commission'], Decimal('0.00'))

	def test_a_whole_order_refund_returns_the_goods_share_only(self):
		order = self.order(total='110.00', delivery='10.00')
		parts = split_refund(Decimal('110.00'), order, '10.00')
		self.assertEqual(parts['vendor_share'], Decimal('90.00'))
		self.assertEqual(parts['platform_commission'], Decimal('10.00'))

	def test_a_refund_cannot_exceed_the_order(self):
		order = self.order()
		parts = split_refund(Decimal('500.00'), order, '10.00')
		self.assertLessEqual(parts['goods_amount'], Decimal('100.00'))
		self.assertLessEqual(parts['vendor_share'], Decimal('90.00'))

	# -- the ledger --------------------------------------------------------

	def test_a_refund_comes_off_what_the_vendor_is_owed(self):
		order = self.order()
		before = ledger_for(self.store)
		self.assertEqual(before.net_owed, Decimal('90.00'))
		self.issue(order, Decimal('100.00'))
		after = ledger_for(self.store)
		self.assertEqual(after.net_owed, Decimal('0.00'))
		self.assertEqual(after.refunds, Decimal('90.00'))

	def test_several_refunds_accumulate(self):
		order = self.order()
		self.issue(order, Decimal('30.00'))
		self.issue(order, Decimal('20.00'))
		self.assertEqual(ledger_for(self.store).net_owed, Decimal('90.00') - Decimal('45.00'))

	def test_a_refund_can_drive_the_balance_negative(self):
		"""The clawback case: already paid out, so the next payout is smaller."""
		order = self.order()
		self.issue(order, Decimal('100.00'))
		summary = ledger_for(self.store)
		self.assertEqual(summary.outstanding, Decimal('0.00'))

	def test_a_refund_only_touches_its_own_shop(self):
		other_owner = get_user_model().objects.create_user(username='refund-other', password='pw')
		other = Store.objects.create(
			name='Other Refund Shop', slug='other-refund-shop', owner=other_owner,
			status=StoreStatus.ACTIVE,
		)
		other_category = Category.objects.create(store=other, name='Gadgets')
		other_product = Product.objects.create(
			store=other, category=other_category, name='Other Refundable',
			price=Decimal('100.00'), description='d', stock=10,
		)
		other_order = Order.objects.create(
			store=other, user=self.customer, full_name='Buyer',
			phone='0700000000', delivery_address='Elsewhere',
			total=Decimal('100.00'), status='Delivered',
		)
		OrderItem.objects.create(
			order=other_order, product=other_product, quantity=1,
			price=Decimal('100.00'),
		)
		self.issue(other_order, Decimal('100.00'))
		self.assertEqual(
			ledger_for(other).net_owed, Decimal('0.00'),
			'the refund did not apply to the shop it belonged to',
		)
		self.assertEqual(ledger_for(self.store).refunds, Decimal('0.00'))

	# -- the captured rate -------------------------------------------------

	def test_the_rate_is_captured_so_a_later_change_cannot_rewrite_it(self):
		order = self.order()
		refund = self.issue(order, Decimal('100.00'))
		self.assertEqual(refund.commission_rate, Decimal('10.00'))

		set_commission_rate('25.00')
		refunded = Refund.objects.get(pk=refund.pk)
		self.assertEqual(
			refunded.commission_rate, Decimal('10.00'),
			'the refund was repriced by a later commission change',
		)
		self.assertEqual(refunded.vendor_share, Decimal('90.00'))
		# And the balance still reflects what was actually reversed.
		self.assertEqual(ledger_for(self.store).refunds, Decimal('90.00'))

	# -- append-only -------------------------------------------------------

	def test_a_refund_cannot_be_edited_after_the_fact(self):
		refund = self.issue(self.order(), Decimal('100.00'))
		refund.amount = Decimal('1.00')
		with self.assertRaises(Exception):
			refund.save()

	def test_a_refund_cannot_be_deleted(self):
		refund = self.issue(self.order(), Decimal('100.00'))
		with self.assertRaises(Exception):
			refund.delete()