"""What the storefront is allowed to publish, and what it is not.

Two independent rules are asserted here, and they fail separately.

SCOPING. `/shop/`, `/shop/<slug>/` and `/search/` are the platform's own
storefront, written when there was exactly one shop. They started from
`Product.objects.all()`, which meant a shop that had opted out of both the
directory and the catalog was still published in the platform's own shop
listing, and its category names still appeared in the platform's own filter
sidebar. A customer's search for a word that matched nothing on the platform
fell through to a vendor's catalogue.

PAUSED PRODUCTS. `is_editable=False` is what the admin labels "Paused". Checkout
refuses these inside the order service (orders/services.py), so nothing sells
one - but until now nothing stopped a listing from advertising it either. The
shop pages and the platform catalog are the display half of that rule.
"""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from products.models import Category, Product

from stores.models import Store, StoreStatus
from stores.utils import get_default_store


def _product(store, category, name, **extra):
	return Product.objects.create(
		store=store, name=name, price=Decimal('10.00'),
		description='d', category=category, stock=5, **extra,
	)


class LegacyStorefrontScopingTests(TestCase):
	"""`/shop/` and `/search/` publish the platform's own shop, and only it."""

	def setUp(self):
		self.vendor = get_user_model().objects.create_user(
			username='pubvendor', password='pw',
		)
		self.platform = get_default_store()
		self.platform_cat = Category.objects.create(
			store=self.platform, name='Public Line',
		)
		self.platform_product = _product(
			self.platform, self.platform_cat, 'Public Widget',
		)

		# A shop that has opted out of both the directory and the catalog. It is
		# ACTIVE, so the only thing keeping it off the platform's pages is that
		# those pages are scoped at all.
		self.opted_out = Store.objects.create(
			name='Opted Out Shop', slug='opted-out-shop', owner=self.vendor,
			status=StoreStatus.ACTIVE,
			is_listed_in_directory=False, is_listed_in_catalog=False,
		)
		self.opted_out_cat = Category.objects.create(
			store=self.opted_out, name='Secret Line',
		)
		self.opted_out_product = _product(
			self.opted_out, self.opted_out_cat, 'Secret Widget',
		)

	def search(self, **params):
		return self.client.get(reverse('products_search:search'), params)

	def test_the_fixture_actually_collides(self):
		"""One search term has to match both shops, or "not found" proves nothing."""
		matching = {
			p.name for p in Product.objects.filter(name__icontains='Widget')
		}
		self.assertEqual(matching, {'Public Widget', 'Secret Widget'})

	def test_the_legacy_shop_page_does_not_publish_another_shops_catalogue(self):
		response = self.client.get('/shop/')
		self.assertContains(response, 'Public Widget')
		self.assertNotContains(response, 'Secret Widget')

	def test_the_legacy_shop_sidebar_does_not_list_another_shops_taxonomy(self):
		response = self.client.get('/shop/')
		self.assertContains(response, 'Public Line')
		self.assertNotContains(response, 'Secret Line')

	def test_search_does_not_fall_through_to_another_shops_catalogue(self):
		response = self.search(q='Widget')
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, 'Public Widget')
		self.assertNotContains(response, 'Secret Widget')

	def test_the_search_filter_list_does_not_list_another_shops_taxonomy(self):
		response = self.search()
		self.assertContains(response, 'Public Line')
		self.assertNotContains(response, 'Secret Line')

	def test_search_by_a_vendors_product_name_never_returns_that_product(self):
		"""And-term matching fails, so the any-term fallback runs.

		Asserted on the result set rather than the body: the page echoes the
		query back into the search box, so the name is in the HTML either way.
		"""
		response = self.search(q='Secret Widget')
		self.assertEqual(response.status_code, 200)
		self.assertEqual(
			[p.name for p in response.context['products']], ['Public Widget'],
		)

	def test_a_vendors_category_slug_selects_nothing(self):
		response = self.client.get('/shop/', {'category': self.opted_out_cat.slug})
		self.assertEqual(response.status_code, 200)
		self.assertNotContains(response, 'Secret Widget')

	def test_sample_rows_are_not_published_as_a_shops_catalogue(self):
		_product(self.platform, self.platform_cat, 'Demo Widget', is_sample=True)
		self.assertNotContains(self.client.get('/shop/'), 'Demo Widget')

	def test_a_paused_product_leaves_the_shop_page_and_search(self):
		Product.objects.filter(pk=self.platform_product.pk).update(is_editable=False)
		self.assertNotContains(self.client.get('/shop/'), 'Public Widget')
		self.assertNotContains(self.search(q='Public'), 'Public Widget')

	def test_resuming_a_product_puts_it_back(self):
		Product.objects.filter(pk=self.platform_product.pk).update(is_editable=False)
		self.assertNotContains(self.client.get('/shop/'), 'Public Widget')
		Product.objects.filter(pk=self.platform_product.pk).update(is_editable=True)
		self.assertContains(self.client.get('/shop/'), 'Public Widget')

	def test_suggested_products_never_include_another_shops_catalogue(self):
		"""Shown when a search returns nothing, which is the easiest miss."""
		response = self.search(q='nothing-matches-this-term')
		self.assertEqual(response.status_code, 200)
		self.assertNotContains(response, 'Secret Widget')


@override_settings(VENDOR_MODE=True)
class ShopPagePausedProductTests(TestCase):
	"""A shop's own storefront stops advertising what the vendor paused."""

	def setUp(self):
		self.owner = get_user_model().objects.create_user(
			username='shoppauseowner', password='pw',
		)
		self.shop = Store.objects.create(
			name='Pause Shop', slug='pause-shop', owner=self.owner,
			status=StoreStatus.ACTIVE, is_listed_in_catalog=True,
		)
		self.category = Category.objects.create(store=self.shop, name='Gadgets')
		self.live = _product(self.shop, self.category, 'Live Widget')
		self.paused = _product(self.shop, self.category, 'Paused Widget')
		Product.objects.filter(pk=self.paused.pk).update(is_editable=False)

	def home(self):
		return self.client.get(reverse('stores:shop_home', args=[self.shop.slug]))

	def category_page(self):
		return self.client.get(
			reverse('stores:shop_category', args=[self.shop.slug, self.category.slug])
		)

	def detail(self, product):
		return self.client.get(
			reverse('stores:shop_product_detail', args=[self.shop.slug, product.slug])
		)

	def test_the_shop_page_lists_the_live_product_and_not_the_paused_one(self):
		response = self.home()
		self.assertContains(response, 'Live Widget')
		self.assertNotContains(response, 'Paused Widget')

	def test_the_category_page_obeys_the_same_rule(self):
		response = self.category_page()
		self.assertContains(response, 'Live Widget')
		self.assertNotContains(response, 'Paused Widget')

	def test_the_related_strip_does_not_recommend_a_paused_product(self):
		response = self.detail(self.live)
		self.assertEqual(response.status_code, 200)
		self.assertNotContains(response, 'Paused Widget')

	def test_a_live_product_still_has_a_page(self):
		self.assertEqual(self.detail(self.live).status_code, 200)

	def test_the_catalog_does_not_advertise_a_paused_product(self):
		Product.objects.filter(pk=self.live.pk).update(is_editable=False)
		response = self.client.get(reverse('stores_platform:catalog'))
		self.assertNotContains(response, 'Live Widget')

	def test_the_catalog_still_lists_an_unpaused_product(self):
		response = self.client.get(reverse('stores_platform:catalog'))
		self.assertContains(response, 'Live Widget')
		self.assertNotContains(response, 'Paused Widget')


class PublicationRuleTests(TestCase):
	"""The rules themselves, independent of any page."""

	def test_shop_published_products_refuses_an_unresolved_shop(self):
		"""A missing store and every store are the same queryset; it must raise."""
		from stores.publication import shop_published_products

		with self.assertRaises(ValueError):
			shop_published_products(None)

	def test_shop_published_products_is_pinned_to_one_shop(self):
		from stores.publication import shop_published_products

		platform = get_default_store()
		other = Store.objects.create(
			name='Rule Shop', slug='rule-shop',
			owner=get_user_model().objects.create_user(username='ruleowner', password='pw'),
		)
		other_cat = Category.objects.create(store=other, name='Gadgets')
		_product(other, other_cat, 'Rule Widget')

		names = {p.name for p in shop_published_products(platform)}
		self.assertNotIn('Rule Widget', names)
