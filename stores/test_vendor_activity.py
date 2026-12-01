"""Tests for the vendor activity feed.

The load-bearing rule is the split by relationship: ORDERS are named because
the buyer has a commercial relationship with the shop; views, cart adds and
wishlists are aggregated and never identify anyone. Getting that wrong would
show a vendor the usernames of customers who never bought from them, which is
exactly what the isolation rule forbids.
"""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from orders.models import Order
from products.models import Category, Product
from stores.models import Store, StoreMembership, StoreMembershipRole, StoreStatus
from users.models_activity import Activity

LIT = override_settings(VENDOR_MODE=True)


@override_settings(VENDOR_MODE=True)
class VendorActivityFeedTests(TestCase):
	def setUp(self):
		User = get_user_model()
		self.vendor = User.objects.create_user(username='feedvendor', password='pw')
		self.buyer = User.objects.create_user(
			username='feedbuyer', password='pw', email='buyer@example.com',
		)
		self.browser = User.objects.create_user(
			username='feedbrowser', password='pw', email='browser@example.com',
		)

		self.shop = Store.objects.create(
			name='Feed Shop', slug='feed-shop', owner=self.vendor,
			status=StoreStatus.ACTIVE,
		)
		self.rival = Store.objects.create(
			name='Rival Feed Shop', slug='rival-feed-shop', owner=self.vendor,
			status=StoreStatus.ACTIVE,
		)
		StoreMembership.objects.create(
			user=self.vendor, store=self.shop, role=StoreMembershipRole.OWNER,
		)
		StoreMembership.objects.create(
			user=self.vendor, store=self.rival, role=StoreMembershipRole.OWNER,
		)
		self.cat = Category.objects.create(store=self.shop, name='Feed')
		self.rival_cat = Category.objects.create(store=self.rival, name='Rival Feed')
		self.product = Product.objects.create(
			store=self.shop, name='Feed Widget', price=Decimal('100.00'),
			description='d', category=self.cat, stock=10,
		)
		self.rival_product = Product.objects.create(
			store=self.rival, name='Rival Widget', price=Decimal('100.00'),
			description='d', category=self.rival_cat, stock=10,
		)

		self.client.force_login(self.vendor)

	def _order(self, store, product, customer, full_name='Real Buyer Name'):
		order = Order.objects.create(
			store=store, user=customer, full_name=full_name, phone='07000000000',
			delivery_address='1 Somewhere', total=Decimal('100.00'), status='Completed',
		)
		Activity.objects.create(
			user=customer, activity_type='order', order_id=order.id, store=store,
		)
		return order

	def _activity(self, kind, store, product, user):
		return Activity.objects.create(
			user=user, activity_type=kind, product=product, store=store,
		)

	def test_the_feed_is_scoped_to_the_vendors_own_shop(self):
		self._activity('view', self.shop, self.product, self.browser)
		self._activity('view', self.rival, self.rival_product, self.browser)

		response = self.client.get(reverse('stores_vendor:activity'))
		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.context['summary']['views'], 1)
		names = [row['product'] for row in response.context['interest']]
		self.assertIn('Feed Widget', names)
		self.assertNotIn('Rival Widget', names)

	def test_buyers_are_named_because_they_bought(self):
		order = self._order(self.shop, self.product, self.buyer)
		response = self.client.get(reverse('stores_vendor:activity'))
		buyers = response.context['buyers']
		self.assertEqual(len(buyers), 1)
		self.assertEqual(buyers[0]['customer'], 'Real Buyer Name')
		self.assertEqual(buyers[0]['order_number'], order.number)

	def test_a_rivals_buyers_are_never_listed(self):
		self._order(self.shop, self.product, self.buyer, full_name='My Buyer')
		self._order(self.rival, self.rival_product, self.buyer, full_name='Their Buyer')
		response = self.client.get(reverse('stores_vendor:activity'))
		names = [buyer['customer'] for buyer in response.context['buyers']]
		self.assertIn('My Buyer', names)
		self.assertNotIn('Their Buyer', names)

	def test_non_buyers_are_never_identified(self):
		"""The core rule: interest is counted, people are not named."""
		self._activity('view', self.shop, self.product, self.browser)
		self._activity('cart_add', self.shop, self.product, self.browser)
		self._activity('wishlist_add', self.shop, self.product, self.browser)

		response = self.client.get(reverse('stores_vendor:activity'))
		body = response.content.decode()

		self.assertNotIn('feedbrowser', body)
		self.assertNotIn('browser@example.com', body)
		self.assertEqual(response.context['buyers'], [])

	def test_the_browser_username_does_not_leak_into_the_context(self):
		self._activity('view', self.shop, self.product, self.browser)
		response = self.client.get(reverse('stores_vendor:activity'))
		serialised = repr(response.context['interest'])
		self.assertNotIn('feedbrowser', serialised)

	def test_interest_is_aggregated_per_product(self):
		self._activity('view', self.shop, self.product, self.browser)
		self._activity('view', self.shop, self.product, self.buyer)
		self._activity('cart_add', self.shop, self.product, self.browser)
		response = self.client.get(reverse('stores_vendor:activity'))
		rows = {row['product']: row for row in response.context['interest']}
		self.assertEqual(rows['Feed Widget']['views'], 2)
		self.assertEqual(rows['Feed Widget']['cart_adds'], 1)
		self.assertEqual(rows['Feed Widget']['total'], 3)

	def test_the_summary_counts_only_this_shop(self):
		self._activity('view', self.shop, self.product, self.browser)
		self._activity('view', self.shop, self.product, self.buyer)
		self._activity('view', self.rival, self.rival_product, self.browser)
		response = self.client.get(reverse('stores_vendor:activity'))
		summary = response.context['summary']
		self.assertEqual(summary['views'], 2)
		self.assertEqual(summary['orders'], 0)

	def test_the_feed_is_gated_by_vendor_mode(self):
		"""With the layer dark, the feed does not exist at all."""
		with override_settings(VENDOR_MODE=False):
			self.assertEqual(
				self.client.get(reverse('stores_vendor:activity')).status_code, 404
			)

	def test_the_feed_opens_with_vendor_mode(self):
		self.assertEqual(
			self.client.get(reverse('stores_vendor:activity')).status_code, 200
		)

	def test_an_outsider_gets_nothing(self):
		outsider = get_user_model().objects.create_user(username='feedoutsider', password='pw')
		self.client.force_login(outsider)
		self.assertNotEqual(
			self.client.get(reverse('stores_vendor:activity')).status_code, 200
		)

	def test_an_anonymous_visitor_gets_nothing(self):
		self.client.logout()
		self.assertNotEqual(
			self.client.get(reverse('stores_vendor:activity')).status_code, 200
		)