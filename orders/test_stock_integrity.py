"""Stock restoration correctness.

Two real inventory bugs, both surfaced by cancelling an order:

1. Restoration added the quantity back to BOTH the variant and the parent
   product. A variant order never decremented the parent product, so every
   cancellation inflated the product's count by the quantity sold.
2. Restoration did not check that stock had ever been reserved. Orders created
   outside place_order_group - by the admin, by sample data - never had stock
   taken, and cancelling one handed back stock that was never removed.

These tests place a real order, then cancel it, and read the stock numbers.
"""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase

from orders.models import Cart, CartItem, Order, OrderAuditLog, OrderItem
from orders.services import place_order_group
from orders.utils import reverse_order_stock, stock_was_reserved
from products.models import Category, Product, ProductVariant
from stores.models import Store, StoreStatus
from stores.utils import get_default_store


class StockReversalTests(TestCase):
	def setUp(self):
		User = get_user_model()
		self.user = User.objects.create_user(username='stockuser', password='pw')
		self.store = get_default_store()
		self.category = Category.objects.create(store=self.store, name='Stock')
		self.plain = Product.objects.create(
			store=self.store, name='Plain Widget', price=Decimal('5000.00'),
			description='d', category=self.category, stock=10, size='medium',
		)
		self.parent = Product.objects.create(
			store=self.store, name='Parent Widget', price=Decimal('8000.00'),
			description='d', category=self.category, stock=10, size='medium',
		)
		self.variant = ProductVariant.objects.create(
			product=self.parent, name='Large',
			additional_price=Decimal('1000.00'), stock=4,
		)

	def _order(self, product, variant=None, quantity=1):
		cart = Cart.objects.create(user=self.user, store=self.store)
		line = CartItem.objects.create(
			cart=cart, product=product, variant=variant,
			quantity=quantity, price=product.price,
		)
		order = place_order_group(
			items=[line], payment_method='paystack', status='Processing',
			user=self.user, store=self.store, full_name='Buyer', phone='0',
			delivery_address='a', cart=cart,
		)
		return order

	def test_a_plain_order_restores_only_the_product(self):
		self.plain.refresh_from_db()
		self.assertEqual(self.plain.stock, 10)
		order = self._order(self.plain, quantity=2)
		self.plain.refresh_from_db()
		self.assertEqual(self.plain.stock, 8, 'stock was not reserved')

		reverse_order_stock(order)
		self.plain.refresh_from_db()
		self.assertEqual(self.plain.stock, 10, 'stock was not restored')

	def test_a_variant_order_does_not_inflate_the_parent_product(self):
		"""The bug: restoration credited the parent too."""
		self.parent.refresh_from_db()
		self.variant.refresh_from_db()
		parent_before = self.parent.stock

		order = self._order(self.parent, variant=self.variant, quantity=2)
		self.parent.refresh_from_db()
		self.variant.refresh_from_db()
		self.assertEqual(self.variant.stock, 2, 'variant stock was not reserved')
		self.assertEqual(
			self.parent.stock, parent_before,
			'reserving a variant must not touch the parent stock',
		)

		reverse_order_stock(order)
		self.parent.refresh_from_db()
		self.variant.refresh_from_db()
		self.assertEqual(self.variant.stock, 4, 'variant stock was not restored')
		self.assertEqual(
			self.parent.stock, parent_before,
			'cancelling a variant order inflated the parent product stock',
		)

	def test_an_order_that_never_reserved_stock_gives_none_back(self):
		"""Created outside place_order_group, so no stock was ever taken."""
		order = Order.objects.create(
			store=self.store, user=self.user, full_name='Imported',
			phone='0', delivery_address='a', total=Decimal('5000.00'),
			status='Completed',
		)
		OrderItem.objects.create(
			order=order, product=self.plain, quantity=2, price=Decimal('5000.00'),
		)
		self.assertFalse(stock_was_reserved(order))

		self.plain.refresh_from_db()
		before = self.plain.stock
		result = reverse_order_stock(order)
		self.plain.refresh_from_db()

		self.assertEqual(
			self.plain.stock, before,
			'stock was restored for an order that never reserved any',
		)
		self.assertEqual(result.get('skipped'), 'no_reservation_marker')

	def test_reversal_is_only_applied_once(self):
		order = self._order(self.plain, quantity=1)
		reverse_order_stock(order)
		self.plain.refresh_from_db()
		after_first = self.plain.stock

		reverse_order_stock(order)
		self.plain.refresh_from_db()
		self.assertEqual(
			self.plain.stock, after_first,
			'a second reversal credited the stock twice',
		)

	def test_stock_was_reserved_is_true_after_a_real_order(self):
		order = self._order(self.plain, quantity=1)
		self.assertTrue(stock_was_reserved(order))
		self.assertTrue(
			OrderAuditLog.objects.filter(order=order, action='stock_reduction').exists()
		)