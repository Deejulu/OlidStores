"""Every Activity row must carry the shop it happened in.

Regression test, in the same spirit as the end-to-end test that caught an order
being attributed to the platform store instead of the shop it was bought from.

The failure this guards against is silent: `Activity.objects.create(...)` with
no `store=` succeeds, writes a row, and looks completely healthy. Nothing
downstream fails at write time. The vendor's activity feed is simply empty, or
worse, cross-shop. A test has to assert the attribution explicitly or it will
never be noticed.
"""

from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from orders.models import Cart, CartItem, Order
from products.models import Category, Product
from stores.models import Store, StoreMembership, StoreMembershipRole, StoreStatus
from stores.utils import get_default_store
from users.models_activity import Activity

LIT = override_settings(VENDOR_MODE=True)


class ActivityAttributionTests(TestCase):
	"""All four activity types must attribute themselves to a shop."""

	def setUp(self):
		User = get_user_model()
		self.customer = User.objects.create_user(username='actcust', password='pw')
		self.vendor = User.objects.create_user(username='actvend', password='pw')
		self.platform = get_default_store()

		self.shop = Store.objects.create(
			name='Attribution Shop', slug='attribution-shop', owner=self.vendor,
			status=StoreStatus.ACTIVE,
		)
		StoreMembership.objects.create(
			user=self.vendor, store=self.shop, role=StoreMembershipRole.OWNER,
		)
		self.category = Category.objects.create(store=self.shop, name='Attribution')
		self.product = Product.objects.create(
			store=self.shop, name='Attributed Widget', price=Decimal('5000.00'),
			description='d', category=self.category, stock=10, size='medium',
		)
		self.client.force_login(self.customer)

	def _only_activity(self):
		return Activity.objects.get()

	def _assert_attributed(self, expected_type, expected_store):
		row = self._only_activity()
		self.assertEqual(row.activity_type, expected_type)
		self.assertEqual(row.store_id, expected_store.pk)
		self.assertIsNotNone(
			row.store_id,
			f'{expected_type} activity was written with store=NULL',
		)

	def _checkout_amount_kobo(self, cart, reference):
		"""Pay the amount the view will expect: goods plus delivery.

		The view compares the Paystack amount against goods + delivery, so a
		mock that omits the delivery fee is rejected before an order exists.
		"""
		from delivery.services import calculate
		quote = calculate(cart.items.all(), 'Delta', 'Warri South', '', store=self.shop)
		self.assertTrue(quote.is_available, quote.reason)
		return int(round(float(cart.total_price() + (quote.amount or 0)) * 100))

	def _pay(self, cart, reference):
		amount_kobo = self._checkout_amount_kobo(cart, reference)
		with mock.patch('orders.views._verify_paystack_reference') as verify:
			verify.return_value = {
				'status': True,
				'data': {
					'status': 'success', 'amount': amount_kobo,
					'currency': 'NGN', 'reference': reference,
				},
			}
			return self.client.post(reverse('orders:checkout'), {
				'payment_method': 'paystack',
				'paystack_reference': reference,
				'full_name': 'Attribution Customer',
				'phone': '07000000000',
				'email': 'attribution@example.com',
				'delivery_address': '1 Test Road',
				'delivery_state': 'Delta',
				'delivery_lga': 'Warri South',
			})

	# ------------------------------------------------------------------ #

	def test_viewing_a_product_is_attributed_to_that_shop(self):
		with LIT:
			response = self.client.get(
				reverse('stores:shop_product_detail', args=[self.shop.slug, self.product.slug])
			)
		self.assertEqual(response.status_code, 200)
		self._assert_attributed('view', self.shop)

	def test_adding_to_the_cart_is_attributed_to_that_shop(self):
		self.client.post(reverse('orders:add_to_cart'), {
			'product_id': self.product.pk, 'quantity': '1',
		})
		self._assert_attributed('cart_add', self.shop)

	def test_a_bulk_add_is_attributed_to_that_shop(self):
		self.client.post(reverse('orders:bulk_add_to_cart'), {
			'product_ids': [str(self.product.pk)], 'quantity': '1',
		})
		self._assert_attributed('cart_add', self.shop)

	def test_adding_to_the_wishlist_is_attributed_to_that_shop(self):
		self.client.post(reverse('users:wishlist_add'), {
			'product_id': self.product.pk,
		})
		self._assert_attributed('wishlist_add', self.shop)

	def test_placing_an_order_is_attributed_to_that_shop(self):
		cart = Cart.objects.create(user=self.customer, store=self.shop)
		CartItem.objects.create(
			cart=cart, product=self.product, quantity=1, price=Decimal('5000.00'),
		)

		self._pay(cart, 'ACT-ATTRIBUTION-1')

		order = Order.objects.order_by('-id').first()
		self.assertIsNotNone(order, 'no order was created')
		self.assertEqual(order.store_id, self.shop.pk)
		self._assert_attributed('order', self.shop)

	def test_every_four_types_are_covered_by_this_file(self):
		"""If a fifth type is added, this fails until it is asserted here."""
		self.assertEqual(
			{value for value, _ in Activity.ACTIVITY_TYPES},
			{'view', 'cart_add', 'wishlist_add', 'order'},
		)

	def test_no_activity_is_left_unattributed_after_a_full_journey(self):
		"""The whole customer path, then nothing may be store-less."""
		with LIT:
			self.client.get(
				reverse('stores:shop_product_detail', args=[self.shop.slug, self.product.slug])
			)
		self.client.post(reverse('orders:add_to_cart'), {
			'product_id': self.product.pk, 'quantity': '1',
		})
		self.client.post(reverse('users:wishlist_add'), {'product_id': self.product.pk})

		cart = Cart.objects.get(user=self.customer)
		self._pay(cart, 'ACT-FULL-1')

		written = list(Activity.objects.values_list('activity_type', 'store_id'))
		self.assertEqual(len(written), 4, f'expected four activity rows, got {written}')
		self.assertEqual(
			sorted(kind for kind, _ in written),
			['cart_add', 'order', 'view', 'wishlist_add'],
		)
		unattributed = [kind for kind, store_id in written if store_id is None]
		self.assertEqual(unattributed, [], 'activity rows written without a shop')

	def test_two_shops_activity_is_filterable_and_never_mixed(self):
		"""The point of attributing it: a vendor feed has something to filter on."""
		User = get_user_model()
		other_customer = User.objects.create_user(username='actcust2', password='pw')
		other = Store.objects.create(
			name='Other Attribution Shop', slug='other-attribution',
			owner=self.vendor, status=StoreStatus.ACTIVE,
		)
		other_cat = Category.objects.create(store=other, name='Other')
		other_product = Product.objects.create(
			store=other, name='Other Widget', price=Decimal('10.00'),
			description='d', category=other_cat, stock=5,
		)

		# Two different customers, one per shop, so the cross-shop conflict
		# flow is not what is under test here.
		self.client.post(reverse('orders:add_to_cart'), {
			'product_id': self.product.pk, 'quantity': '1',
		})
		self.client.force_login(other_customer)
		self.client.post(reverse('orders:add_to_cart'), {
			'product_id': other_product.pk, 'quantity': '1',
		})

		mine = sorted(
			Activity.objects.filter(store=self.shop).values_list('activity_type', flat=True)
		)
		theirs = sorted(
			Activity.objects.filter(store=other).values_list('activity_type', flat=True)
		)
		self.assertEqual(mine, ['cart_add'])
		self.assertEqual(theirs, ['cart_add'])
		self.assertEqual(
			Activity.objects.filter(store=None).count(), 0,
			'an unattributed row would appear in every vendor feed at once',
		)