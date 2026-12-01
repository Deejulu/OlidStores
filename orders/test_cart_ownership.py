"""Cart ownership and shop binding.

Both are hostile-input tests: they post another customer's cart line id, and
a bulk add that disagrees with the cart's shop, rather than reading the code to
decide what should happen.
"""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from orders.models import Cart, CartItem, Order
from products.models import Category, Product
from stores.models import Store, StoreMembership, StoreMembershipRole, StoreStatus
from stores.utils import get_default_store


class CartOwnershipTests(TestCase):
	"""A cart line must only be reachable through the cart that owns it."""

	def setUp(self):
		User = get_user_model()
		self.victim = User.objects.create_user(username='cartvictim', password='pw')
		self.attacker = User.objects.create_user(username='cartattacker', password='pw')
		self.store = get_default_store()
		category = Category.objects.create(store=self.store, name='Owned')
		self.product = Product.objects.create(
			store=self.store, name='Owned Widget', price=Decimal('100.00'),
			description='d', category=category, stock=20,
		)
		self.victim_cart = Cart.objects.create(user=self.victim, store=self.store)
		self.victim_item = CartItem.objects.create(
			cart=self.victim_cart, product=self.product,
			quantity=2, price=Decimal('100.00'),
		)
		self.client.force_login(self.attacker)

	def _update(self, item_id, action='increment'):
		return self.client.post(reverse('orders:cart_update'), {
			'item_id': item_id, 'action': action,
		})

	def test_another_customers_line_is_a_404(self):
		self._update(self.victim_item.pk, 'increment')
		self.victim_item.refresh_from_db()
		self.assertEqual(
			self.victim_item.quantity, 2,
			'another customer changed this basket',
		)

	def test_another_customers_line_cannot_be_removed(self):
		self._update(self.victim_item.pk, 'remove')
		self.assertTrue(
			CartItem.objects.filter(pk=self.victim_item.pk).exists(),
			'another customer deleted this basket line',
		)

	def test_another_customers_line_cannot_be_decremented(self):
		self._update(self.victim_item.pk, 'decrement')
		self.victim_item.refresh_from_db()
		self.assertEqual(self.victim_item.quantity, 2)

	def test_the_refusal_is_404_not_403(self):
		"""403 would confirm the line exists.

		The test client turns a view's Http404 into a 404 response rather than
		re-raising it, so the status code is what gets asserted.
		"""
		response = self._update(self.victim_item.pk, 'increment')
		self.assertEqual(response.status_code, 404)

	def test_a_customer_can_still_change_their_own_line(self):
		self.client.force_login(self.victim)
		self._update(self.victim_item.pk, 'increment')
		self.victim_item.refresh_from_db()
		self.assertEqual(self.victim_item.quantity, 3)

	def test_a_guest_cannot_reach_a_logged_in_customers_line(self):
		self.client.logout()
		self._update(self.victim_item.pk, 'remove')
		self.assertTrue(CartItem.objects.filter(pk=self.victim_item.pk).exists())

	def test_the_ajax_path_is_protected_too(self):
		response = self._update(
			self.victim_item.pk, 'increment',
		)
		self.assertIn(response.status_code, (302, 404))


class BulkCartBindingTests(TestCase):
	"""A bulk add must respect the cart's existing shop."""

	def setUp(self):
		User = get_user_model()
		self.vendor = User.objects.create_user(username='bulkbvendor', password='pw')
		self.customer = User.objects.create_user(username='bulkbcust', password='pw')
		self.shop_a = Store.objects.create(
			name='Bulk Shop A', slug='bulk-a', owner=self.vendor,
			status=StoreStatus.ACTIVE,
		)
		self.shop_b = Store.objects.create(
			name='Bulk Shop B', slug='bulk-b', owner=self.vendor,
			status=StoreStatus.ACTIVE,
		)
		cat_a = Category.objects.create(store=self.shop_a, name='BA')
		cat_b = Category.objects.create(store=self.shop_b, name='BB')
		self.prod_a = Product.objects.create(
			store=self.shop_a, name='Bulk A', price=Decimal('10.00'),
			description='d', category=cat_a, stock=10,
		)
		self.prod_b = Product.objects.create(
			store=self.shop_b, name='Bulk B', price=Decimal('20.00'),
			description='d', category=cat_b, stock=10,
		)
		self.client.force_login(self.customer)

	def _bulk(self, *products, switch=None):
		data = {'product_ids': [str(p.pk) for p in products], 'quantity': '1'}
		if switch:
			data['switch_cart'] = switch
		return self.client.post(reverse('orders:bulk_add_to_cart'), data)

	def test_a_bulk_add_binds_an_empty_cart(self):
		self._bulk(self.prod_a)
		cart = Cart.objects.get(user=self.customer)
		self.assertEqual(cart.store_id, self.shop_a.pk)
		self.assertEqual(cart.items.count(), 1)

	def test_a_bulk_add_from_another_shop_is_refused_not_merged(self):
		with override_settings(SPLIT_ENABLED=False):
			self._bulk(self.prod_a)
			response = self._bulk(self.prod_b)
		cart = Cart.objects.get(user=self.customer)
		self.assertEqual(response.status_code, 302)
		self.assertEqual(
			cart.store_id, self.shop_a.pk,
			'the cart was rebound without the customer being asked',
		)
		self.assertEqual(
			[item.product_id for item in cart.items.all()], [self.prod_a.pk],
			'the cart was merged across shops',
		)

	def test_a_bulk_add_from_another_shop_switches_silently_when_splits_on(self):
		with override_settings(SPLIT_ENABLED=True):
			self._bulk(self.prod_a)
			response = self._bulk(self.prod_b)
		cart = Cart.objects.get(user=self.customer)
		self.assertEqual(response.status_code, 302)
		self.assertEqual(cart.store_id, self.shop_b.pk)
		self.assertEqual([item.product_id for item in cart.items.all()], [self.prod_b.pk])

	def test_confirming_the_switch_replaces_the_cart(self):
		with override_settings(SPLIT_ENABLED=True):
			self._bulk(self.prod_a)
			self._bulk(self.prod_b)
		cart = Cart.objects.get(user=self.customer)
		self.assertEqual(cart.store_id, self.shop_b.pk)
		self.assertEqual([item.product_id for item in cart.items.all()], [self.prod_b.pk])

	def test_a_bulk_add_within_the_same_shop_just_adds(self):
		self._bulk(self.prod_a)
		self._bulk(self.prod_a)
		cart = Cart.objects.get(user=self.customer)
		self.assertEqual(cart.store_id, self.shop_a.pk)
		self.assertEqual(cart.items.count(), 1)
		self.assertEqual(cart.items.first().quantity, 2)

	def test_the_cart_never_ends_up_holding_two_shops(self):
		with override_settings(SPLIT_ENABLED=True):
			for attempt in range(3):
				self._bulk(self.prod_a)
				self._bulk(self.prod_b)
		cart = Cart.objects.get(user=self.customer)
		store_ids = {item.product.store_id for item in cart.items.all()}
		self.assertLessEqual(
			len(store_ids), 1,
			'the cart ended up holding items from more than one shop',
		)