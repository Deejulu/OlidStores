"""VENDOR_MODE ships the tenant layer dark.

With the flag off - which is the default and the state a deployment starts in -
the vendor-facing surfaces must not exist at all, and the site must behave
exactly as it did before the store foreign keys did.

The risk this guards against is not "the feature is missing". It is that a
half-configured shop is reachable by a customer while the layer is still being
proven, which is exactly the situation the flag exists for.
"""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from products.models import Category, Product
from stores.models import Store, StoreMembership, StoreMembershipRole, StoreStatus
from stores.utils import get_default_store


class VendorModeOffTests(TestCase):
	"""Default state: the flag is off."""

	def setUp(self):
		self.User = get_user_model()
		self.root = self.User.objects.create_superuser(
			username='droot', password='pw', email='droot@example.com',
		)
		self.vendor = self.User.objects.create_user(username='dvendor', password='pw')
		self.platform = get_default_store()
		self.vendor_shop = Store.objects.create(
			name='Dark Shop', slug='dark-shop', owner=self.vendor,
			status=StoreStatus.ACTIVE, is_listed_in_directory=True,
			is_listed_in_catalog=True,
		)
		StoreMembership.objects.create(
			user=self.vendor, store=self.vendor_shop,
			role=StoreMembershipRole.OWNER,
		)
		category = Category.objects.create(store=self.vendor_shop, name='Dark')
		Product.objects.create(
			store=self.vendor_shop, name='Dark Widget', price=Decimal('10.00'),
			description='d', category=category, stock=5,
		)

	def test_the_flag_defaults_to_off(self):
		from e_stores.settings import VENDOR_MODE
		self.assertFalse(VENDOR_MODE)

	def test_the_platform_shop_still_serves(self):
		"""The site that existed before the tenant layer must keep working."""
		response = self.client.get(reverse('stores:shop_home', args=[self.platform.slug]))
		self.assertEqual(response.status_code, 200)

	def test_a_vendor_shop_is_not_served(self):
		response = self.client.get(reverse('stores:shop_home', args=[self.vendor_shop.slug]))
		self.assertEqual(response.status_code, 404)

	def test_a_vendor_shop_is_not_confirmed_to_exist(self):
		"""404, not a friendly "not currently available" page.

		Telling a stranger that a shop is merely paused confirms it is configured.
		"""
		response = self.client.get(reverse('stores:shop_home', args=[self.vendor_shop.slug]))
		self.assertEqual(response.status_code, 404)
		self.assertNotContains(response, 'not currently available', status_code=404)
		self.assertNotContains(response, 'Dark Shop', status_code=404)

	def test_the_shop_directory_is_not_served(self):
		self.assertEqual(
			self.client.get(reverse('stores_platform:directory')).status_code, 404
		)

	def test_the_catalog_is_not_served(self):
		self.assertEqual(
			self.client.get(reverse('stores_platform:catalog')).status_code, 404
		)

	def test_the_vendor_dashboard_is_not_served(self):
		self.client.force_login(self.vendor)
		self.assertEqual(
			self.client.get(reverse('stores_vendor:home')).status_code, 404
		)

	def test_admin_oversight_is_not_served(self):
		self.client.force_login(self.root)
		self.assertEqual(
			self.client.get(reverse('stores_admin:admin_business_owners')).status_code, 404
		)

	def test_the_legacy_storefront_still_works(self):
		"""Checkout and the old product page are not vendor surfaces."""
		cat = Category.objects.create(store=self.platform, name='Legacy')
		product = Product.objects.create(
			store=self.platform, name='Legacy Widget', price=Decimal('20.00'),
			description='d', category=cat, stock=3, size='medium',
		)
		response = self.client.get(f'/shop/{product.slug}/', follow=True)
		self.assertEqual(response.status_code, 200)
		self.assertEqual(
			response.redirect_chain[-1][0],
			f'/shops/{self.platform.slug}/product/{product.slug}/',
		)


@override_settings(VENDOR_MODE=True)
class VendorModeOnTests(TestCase):
	"""With the flag on, the same surfaces answer."""

	def setUp(self):
		self.User = get_user_model()
		self.vendor = self.User.objects.create_user(username='ovendor', password='pw')
		self.shop = Store.objects.create(
			name='On Shop', slug='on-shop', owner=self.vendor,
			status=StoreStatus.ACTIVE, is_listed_in_directory=True,
			is_listed_in_catalog=True,
		)
		StoreMembership.objects.create(
			user=self.vendor, store=self.shop, role=StoreMembershipRole.OWNER,
		)

	def test_the_vendor_shop_is_served(self):
		response = self.client.get(reverse('stores:shop_home', args=[self.shop.slug]))
		self.assertEqual(response.status_code, 200)

	def test_the_directory_is_served(self):
		response = self.client.get(reverse('stores_platform:directory'))
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, 'On Shop')

	def test_the_catalog_is_served(self):
		self.assertEqual(
			self.client.get(reverse('stores_platform:catalog')).status_code, 200
		)

	def test_the_vendor_dashboard_is_served(self):
		self.client.force_login(self.vendor)
		self.assertEqual(self.client.get(reverse('stores_vendor:home')).status_code, 200)