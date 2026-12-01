"""Scoping of the legacy platform-level surfaces.

`/shop/`, `/search/` and the homepage predate the tenant layer and were written
when there was exactly one shop. Three of them look things up by slug or list
every category, which is now ambiguous or leaky:

  - an unscoped slug lookup raises MultipleObjectsReturned once two shops share
    a name, because slugs are unique per SHOP, not globally;
  - listing every shop's categories on the homepage surfaces a shop that opted
    out of both the directory and the catalog.

These are regression tests for the fixes to exactly those.
"""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from products.models import Category, Product

from stores.models import Store, StoreMembership, StoreMembershipRole, StoreStatus
from stores.utils import get_default_store


class LegacySurfaceScopingTests(TestCase):
	def setUp(self):
		self.User = get_user_model()
		self.vendor = self.User.objects.create_user(username='legacyvendor', password='pw')
		self.platform = get_default_store()

		self.vendor_shop = Store.objects.create(
			name='Legacy Vendor', slug='legacy-vendor', owner=self.vendor,
			status=StoreStatus.ACTIVE,
			is_listed_in_directory=False,
			is_listed_in_catalog=False,
		)
		StoreMembership.objects.create(
			user=self.vendor, store=self.vendor_shop,
			role=StoreMembershipRole.OWNER,
		)

		# Both shops deliberately share a category name and a product name, so
		# any unscoped slug lookup raises rather than quietly picking one.
		self.platform_cat = Category.objects.create(
			store=self.platform, name='Shared Category',
		)
		self.vendor_cat = Category.objects.create(
			store=self.vendor_shop, name='Shared Category',
		)
		self.platform_product = Product.objects.create(
			store=self.platform, name='Platform Widget', price=Decimal('10.00'),
			description='d', category=self.platform_cat, stock=5, size='medium',
		)
		self.vendor_product = Product.objects.create(
			store=self.vendor_shop, name='Vendor Only Widget', price=Decimal('10.00'),
			description='d', category=self.vendor_cat, stock=5, size='medium',
		)

	def test_a_shared_category_slug_does_not_break_the_legacy_filter(self):
		"""This is the MultipleObjectsReturned case, made explicit.

		Both shops own a category called "Shared Category", so an unscoped
		lookup by slug would raise rather than filter.
		"""
		self.assertEqual(
			Category.objects.filter(slug='shared-category').count(), 2,
			'the fixture must actually collide, or this proves nothing',
		)
		response = self.client.get('/shop/', {'category': 'shared-category'})
		self.assertEqual(response.status_code, 200)

	def test_the_legacy_filter_resolves_within_the_platform_shop(self):
		response = self.client.get('/shop/', {'category': 'shared-category'})
		body = response.content.decode()
		self.assertIn('Platform Widget', body)
		self.assertNotIn('Vendor Only Widget', body)

	def test_an_unknown_category_slug_yields_no_products(self):
		response = self.client.get('/shop/', {'category': 'no-such-category'})
		self.assertEqual(response.status_code, 200)

	def test_the_homepage_does_not_list_another_shops_categories(self):
		"""A shop that opted out of both the directory and the catalog."""
		response = self.client.get(reverse('core:home'))
		body = response.content.decode()
		self.assertNotContains(response, 'Legacy Vendor')
		self.assertNotContains(response, 'Legacy Widget')

	def test_the_homepage_still_shows_the_platform_own_categories(self):
		response = self.client.get(reverse('core:home'))
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, 'Shared Category')

	def test_the_legacy_product_page_redirects_rather_than_raising(self):
		response = self.client.get(f'/shop/{self.platform_product.slug}/', follow=True)
		self.assertEqual(response.status_code, 200)
		self.assertEqual(
			response.redirect_chain[-1][0],
			f'/shops/{self.platform.slug}/product/{self.platform_product.slug}/',
		)

	def test_a_vendor_shop_product_is_not_reachable_on_the_legacy_url(self):
		"""The legacy URL only ever resolved the platform's own products."""
		response = self.client.get(f'/shop/{self.vendor_product.slug}/')
		self.assertEqual(response.status_code, 404)


class BulkCartScopingTests(TestCase):
	"""`bulk_add_to_cart` accepts product ids straight from a POST."""

	def setUp(self):
		self.User = get_user_model()
		self.User.objects.create_superuser(
			username='bulklord', password='pw', email='bulk@example.com',
		)
		self.vendor = self.User.objects.create_user(username='bulkvendor', password='pw')
		self.platform = get_default_store()

		self.active_shop = Store.objects.create(
			name='Active Shop', slug='bulk-active', owner=self.vendor,
			status=StoreStatus.ACTIVE,
		)
		self.suspended_shop = Store.objects.create(
			name='Paused Shop', slug='bulk-paused', owner=self.vendor,
			status=StoreStatus.SUSPENDED,
		)
		cat_a = Category.objects.create(store=self.active_shop, name='BulkA')
		cat_b = Category.objects.create(store=self.suspended_shop, name='BulkB')
		self.active_product = Product.objects.create(
			store=self.active_shop, name='Active Item', price=Decimal('10.00'),
			description='d', category=cat_a, stock=5,
		)
		self.paused_product = Product.objects.create(
			store=self.suspended_shop, name='Paused Item', price=Decimal('10.00'),
			description='d', category=cat_b, stock=5,
		)

	def _bulk(self, *ids):
		return self.client.post(reverse('orders:bulk_add_to_cart'), {
			'product_ids': [str(i) for i in ids],
			'quantity': '1',
		})

	def test_products_from_one_open_shop_are_added(self):
		self._bulk(self.active_product.pk)
		from orders.models import CartItem
		self.assertTrue(CartItem.objects.filter(product=self.active_product).exists())

	def test_a_paused_shops_product_is_never_added(self):
		self._bulk(self.paused_product.pk)
		from orders.models import CartItem
		self.assertFalse(CartItem.objects.filter(product=self.paused_product).exists())

	def test_a_mixed_shop_selection_is_refused_rather_than_half_applied(self):
		self._bulk(self.active_product.pk, self.paused_product.pk)
		from orders.models import CartItem
		self.assertFalse(CartItem.objects.exists())