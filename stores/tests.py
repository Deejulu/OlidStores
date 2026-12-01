import json
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from orders.models import Cart, CartItem, Order, PaymentTransaction
from orders.services import place_order_group
from products.models import Category, Product

from .models import (
	Store, StoreMembership, StoreMembershipRole, StoreStatus, StoreStatusEvent,
)
from .utils import get_default_store


class StoreModelTests(TestCase):
	def setUp(self):
		self.User = get_user_model()
		self.owner = self.User.objects.create_user(
			username='shopowner', password='password', email='owner@example.com',
		)
		self.superuser = self.User.objects.create_superuser(
			username='shoproot', password='password', email='root@example.com',
		)

	def test_slug_is_generated_from_the_name(self):
		store = Store.objects.create(name='Vendor A', owner=self.owner)
		self.assertEqual(store.slug, 'vendor-a')

	def test_slug_collisions_are_disambiguated(self):
		first = Store.objects.create(name='Vendor A', owner=self.owner)
		second = Store.objects.create(name='Vendor A', owner=self.owner)
		third = Store.objects.create(name='Vendor A', owner=self.owner)
		self.assertEqual(
			[first.slug, second.slug, third.slug],
			['vendor-a', 'vendor-a-1', 'vendor-a-2'],
		)

	def test_an_explicit_slug_is_preserved(self):
		store = Store.objects.create(name='Vendor A', slug='my-shop', owner=self.owner)
		self.assertEqual(store.slug, 'my-shop')

	def test_directory_listing_is_opt_in(self):
		store = Store.objects.create(
			name='Vendor A', owner=self.owner, status=StoreStatus.ACTIVE,
		)
		self.assertFalse(store.is_listed_in_directory)
		self.assertFalse(store.is_publicly_visible)

		store.is_listed_in_directory = True
		store.save()
		self.assertTrue(store.is_publicly_visible)

	def test_a_suspended_store_is_never_publicly_visible(self):
		store = Store.objects.create(
			name='Vendor A', owner=self.owner,
			status=StoreStatus.SUSPENDED, is_listed_in_directory=True,
		)
		self.assertFalse(store.is_publicly_visible)

	def test_ownership_is_required(self):
		store = Store.objects.create(name='Vendor A', owner=self.owner)
		with self.assertRaises(IntegrityError):
			with transaction.atomic():
				Store.objects.create(
					name='Orphan', owner=None,
				)


class StoreMembershipTests(TestCase):
	def setUp(self):
		self.User = get_user_model()
		self.user = self.User.objects.create_user(username='member', password='password')
		self.store = Store.objects.create(name='Vendor A', owner=self.user)

	def test_membership_is_unique_per_user_and_store(self):
		StoreMembership.objects.create(user=self.user, store=self.store)
		with self.assertRaises(IntegrityError):
			with transaction.atomic():
				StoreMembership.objects.create(user=self.user, store=self.store)

	def test_owner_role_is_the_only_one_that_grants_permissions_in_v1(self):
		membership = StoreMembership.objects.create(
			user=self.user, store=self.store, role=StoreMembershipRole.OWNER,
		)
		self.assertTrue(membership.can('edit_products'))


class DefaultStoreTests(TestCase):
	def test_get_default_store_is_idempotent(self):
		first = get_default_store()
		second = get_default_store()
		self.assertEqual(first.pk, second.pk)
		self.assertEqual(Store.objects.filter(slug='olid-stores').count(), 1)

	def test_default_store_is_active_and_listed(self):
		store = get_default_store()
		self.assertEqual(store.status, StoreStatus.ACTIVE)
		self.assertTrue(store.is_listed_in_directory)

	def test_default_store_owns_a_membership(self):
		store = get_default_store()
		self.assertTrue(
			StoreMembership.objects.filter(store=store, role=StoreMembershipRole.OWNER).exists()
		)


class PerStoreUniquenessTests(TestCase):
	def setUp(self):
		self.User = get_user_model()
		self.user = self.User.objects.create_user(username='tenanted', password='password')
		self.store_a = Store.objects.create(name='Vendor A', owner=self.user)
		self.store_b = Store.objects.create(name='Vendor B', owner=self.user)

	def _product(self, store, name, category):
		return Product.objects.create(
			store=store, name=name, price=Decimal('10.00'),
			description='d', category=category, stock=5,
		)

	def test_two_stores_may_share_a_category_name(self):
		a = Category.objects.create(store=self.store_a, name='Phones')
		b = Category.objects.create(store=self.store_b, name='Phones')
		self.assertEqual(a.name, b.name)
		self.assertNotEqual(a.pk, b.pk)

	def test_a_store_may_not_have_two_categories_of_the_same_name(self):
		Category.objects.create(store=self.store_a, name='Phones')
		with self.assertRaises(IntegrityError):
			with transaction.atomic():
				Category.objects.create(store=self.store_a, name='Phones')

	def test_two_stores_may_each_have_a_product_with_the_same_name(self):
		cat_a = Category.objects.create(store=self.store_a, name='Phones')
		cat_b = Category.objects.create(store=self.store_b, name='Phones')
		first = self._product(self.store_a, 'Blue Shirt', cat_a)
		second = self._product(self.store_b, 'Blue Shirt', cat_b)
		self.assertEqual(first.slug, 'blue-shirt')
		self.assertEqual(second.slug, 'blue-shirt')

	def test_auto_slugs_disambiguate_within_a_store(self):
		cat = Category.objects.create(store=self.store_a, name='Phones')
		first = self._product(self.store_a, 'Blue Shirt', cat)
		second = self._product(self.store_a, 'Blue Shirt', cat)
		self.assertEqual(first.slug, 'blue-shirt')
		self.assertEqual(second.slug, 'blue-shirt-1')

	def test_a_store_may_not_have_two_products_with_the_same_explicit_slug(self):
		cat = Category.objects.create(store=self.store_a, name='Phones')
		self._product(self.store_a, 'Blue Shirt', cat)
		with self.assertRaises(IntegrityError):
			with transaction.atomic():
				Product.objects.create(
					store=self.store_a, name='Something Else', slug='blue-shirt',
					price=Decimal('10.00'), description='d', category=cat, stock=5,
				)

	def test_the_same_explicit_slug_is_allowed_in_another_store(self):
		cat_a = Category.objects.create(store=self.store_a, name='Phones')
		cat_b = Category.objects.create(store=self.store_b, name='Phones')
		first = self._product(self.store_a, 'Blue Shirt', cat_a)
		second = self._product(self.store_b, 'Blue Shirt', cat_b)
		self.assertEqual(first.slug, 'blue-shirt')
		self.assertEqual(second.slug, 'blue-shirt')


class CategoryProtectionTests(TestCase):
	def setUp(self):
		self.User = get_user_model()
		self.user = self.User.objects.create_user(username='protected', password='password')
		self.store = Store.objects.create(name='Vendor A', owner=self.user)
		self.category = Category.objects.create(store=self.store, name='Phones')
		Product.objects.create(
			store=self.store, name='Phone', price=Decimal('10.00'),
			description='d', category=self.category, stock=1,
		)

	def test_deleting_a_category_cannot_delete_a_shops_products(self):
		with self.assertRaises(Exception):
			with transaction.atomic():
				self.category.delete()
		self.assertEqual(Product.objects.filter(store=self.store).count(), 1)

	def test_an_empty_category_can_still_be_deleted(self):
		empty = Category.objects.create(store=self.store, name='Empty')
		empty.delete()
		self.assertFalse(Category.objects.filter(pk=empty.pk).exists())


@override_settings(VENDOR_MODE=True)
class ShopPageScopingTests(TestCase):
	"""Anonymous-visitor isolation on public shop pages.

	An anonymous visitor on shop A's pages must never be able to see shop B's
	products. This is the assertion that matters most in the whole build,
	because cross-shop leakage here is customer-visible rather than a private
	dashboard bug.
	"""

	def setUp(self):
		self.User = get_user_model()
		self.owner_a = self.User.objects.create_user(username='ownera', password='password')
		self.owner_b = self.User.objects.create_user(username='ownerb', password='password')

		self.shop_a = Store.objects.create(
			name='Shop A', owner=self.owner_a, status=StoreStatus.ACTIVE,
		)
		self.shop_b = Store.objects.create(
			name='Shop B', owner=self.owner_b, status=StoreStatus.ACTIVE,
		)

		self.cat_a = Category.objects.create(store=self.shop_a, name='Phones')
		self.cat_b = Category.objects.create(store=self.shop_b, name='Phones')
		self.prod_a = Product.objects.create(
			store=self.shop_a, name='Secret Widget', price=Decimal('10.00'),
			description='A', category=self.cat_a, stock=10,
		)
		self.prod_b = Product.objects.create(
			store=self.shop_b, name='Other Gadget', price=Decimal('20.00'),
			description='B', category=self.cat_b, stock=10,
		)

	def home(self, shop):
		return self.client.get(reverse('stores:shop_home', args=[shop.slug]))

	def detail(self, shop, product):
		return self.client.get(
			reverse('stores:shop_product_detail', args=[shop.slug, product.slug])
		)

	def test_shop_home_shows_only_that_shops_products(self):
		response = self.home(self.shop_a)
		self.assertEqual(response.status_code, 200)
		body = response.content.decode()
		self.assertIn('Secret Widget', body)
		self.assertNotIn('Other Gadget', body)

	def test_ajax_shop_and_category_pages_return_only_the_scoped_product_grid(self):
		urls = (
			reverse('stores:shop_home', args=[self.shop_a.slug]),
			reverse('stores:shop_category', args=[self.shop_a.slug, self.cat_a.slug]),
		)
		for url in urls:
			with self.subTest(url=url):
				response = self.client.get(url, {'ajax': '1'})
				self.assertEqual(response.status_code, 200)
				self.assertTrue(response.content.lstrip().startswith(b'<div class="products-grid">'))
				self.assertIn(b'Secret Widget', response.content)
				self.assertNotIn(b'Other Gadget', response.content)
				self.assertNotIn(b'<!DOCTYPE html>', response.content)
				self.assertNotIn(b'main-header', response.content)

	def test_ajax_vendor_preview_returns_only_the_scoped_product_grid(self):
		StoreMembership.objects.create(
			user=self.owner_a, store=self.shop_a, role=StoreMembershipRole.OWNER,
		)
		self.client.force_login(self.owner_a)

		response = self.client.get(reverse('stores_vendor:shop_preview'), {'ajax': '1'})

		self.assertEqual(response.status_code, 200)
		self.assertTrue(response.content.lstrip().startswith(b'<div class="products-grid">'))
		self.assertIn(b'Secret Widget', response.content)
		self.assertNotIn(b'Other Gadget', response.content)
		self.assertNotIn(b'<!DOCTYPE html>', response.content)

	def test_shop_home_shows_only_that_shops_categories(self):
		self.cat_a2 = Category.objects.create(store=self.shop_a, name='Only In A')
		response = self.home(self.shop_a)
		self.assertContains(response, 'Only In A')
		self.cat_b2 = Category.objects.create(store=self.shop_b, name='Only In B')
		response_b = self.home(self.shop_b)
		self.assertContains(response_b, 'Only In B')
		self.assertNotContains(response_b, 'Only In A')

	def test_a_product_from_another_shop_is_not_reachable(self):
		response = self.detail(self.shop_a, self.prod_b)
		self.assertEqual(response.status_code, 404)

	def test_a_category_from_another_shop_is_not_reachable(self):
		"""A slug that exists only in another shop must 404 here.

		Both shops deliberately have a category called "Phones", so this uses a
		name unique to shop B to prove the lookup is scoped and not merely
		coincidentally satisfied by shop A's own same-named category.
		"""
		only_b = Category.objects.create(store=self.shop_b, name='Bobs Secret Line')
		response = self.client.get(
			reverse('stores:shop_category', args=[self.shop_a.slug, only_b.slug])
		)
		self.assertEqual(response.status_code, 404)

	def test_a_shared_category_name_resolves_within_the_visiting_shop(self):
		"""Shop A's own "Phones" is reachable on shop A, never shop B's copy."""
		self.assertEqual(self.cat_a.slug, self.cat_b.slug)
		response = self.client.get(
			reverse('stores:shop_category', args=[self.shop_a.slug, self.cat_a.slug])
		)
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, 'Secret Widget')
		self.assertNotContains(response, 'Other Gadget')

	def test_related_products_stay_inside_the_shop(self):
		sibling = Product.objects.create(
			store=self.shop_a, name='Sibling Of Widget', price=Decimal('11.00'),
			description='C', category=self.cat_a, stock=10,
		)
		response = self.detail(self.shop_a, self.prod_a)
		self.assertContains(response, 'Sibling Of Widget')
		self.assertNotContains(response, 'Other Gadget')
		self.assertEqual(sibling.store_id, self.shop_a.pk)

	def test_an_unknown_shop_slug_is_a_404(self):
		response = self.client.get(reverse('stores:shop_home', args=['no-such-shop']))
		self.assertEqual(response.status_code, 404)

	def test_sample_products_are_hidden_from_the_public(self):
		Product.objects.create(
			store=self.shop_a, name='Sample Thing', price=Decimal('5.00'),
			description='D', category=self.cat_a, stock=1, is_sample=True,
		)
		response = self.home(self.shop_a)
		self.assertNotContains(response, 'Sample Thing')


@override_settings(VENDOR_MODE=True)
class ShopAvailabilityTests(TestCase):
	def setUp(self):
		self.User = get_user_model()
		self.owner = self.User.objects.create_user(username='vendor4', password='password')
		self.cat = None

	def _shop(self, status):
		shop = Store.objects.create(name='Shop X', slug=f'shop-x-{status}', owner=self.owner, status=status)
		Category.objects.create(store=shop, name='Phones')
		Product.objects.create(
			store=shop, name='Zorblat Gizmo', price=Decimal('10.00'),
			description='d', category=self.cat or Category.objects.filter(store=shop).first(),
			stock=5,
		)
		return shop

	def test_a_suspended_shop_is_not_served_publicly(self):
		shop = self._shop(StoreStatus.SUSPENDED)
		response = self.client.get(reverse('stores:shop_home', args=[shop.slug]))
		self.assertEqual(response.status_code, 404)
		self.assertNotContains(response, 'Zorblat Gizmo', status_code=404)

	def test_a_suspended_shop_still_exists_as_an_address(self):
		"""404 rather than 403, but a friendlier page than a bare 404.

		A customer who clicked through from the catalog deserves to know the shop
	 is paused; the status code must still be 404 so nothing is confirmed.
		"""
		shop = self._shop(StoreStatus.SUSPENDED)
		response = self.client.get(reverse('stores:shop_home', args=[shop.slug]))
		self.assertEqual(response.status_code, 404)
		self.assertTemplateUsed(response, 'stores/shop_unavailable.html')

	def test_each_non_active_status_is_private(self):
		for status in (
			StoreStatus.DRAFT, StoreStatus.SUBMITTED, StoreStatus.APPROVED,
			StoreStatus.PAYOUT_SETUP_PENDING, StoreStatus.VERIFICATION_FAILED,
			StoreStatus.SUSPENDED,
		):
			shop = self._shop(status)
			response = self.client.get(reverse('stores:shop_home', args=[shop.slug]))
			self.assertEqual(response.status_code, 404, f'{status} must not be public')


class CartBindingDecisionTests(TestCase):
	def setUp(self):
		self.User = get_user_model()
		self.user = self.User.objects.create_user(username='binder', password='password')
		self.shop_a = Store.objects.create(name='Shop A', owner=self.user, status=StoreStatus.ACTIVE)
		self.shop_b = Store.objects.create(name='Shop B', owner=self.user, status=StoreStatus.ACTIVE)
		self.cart = Cart.objects.create(user=self.user, store=self.shop_a)
		self.cat_a = Category.objects.create(store=self.shop_a, name='Phones')
		self.prod_a = Product.objects.create(
			store=self.shop_a, name='Widget', price=Decimal('10.00'),
			description='d', category=self.cat_a, stock=5,
		)
		self.cat_b = Category.objects.create(store=self.shop_b, name='Shoes')
		self.prod_b = Product.objects.create(
			store=self.shop_b, name='Sneaker', price=Decimal('20.00'),
			description='d', category=self.cat_b, stock=5,
		)
		self.client.force_login(self.user)

	def test_same_shop_is_a_plain_add(self):
		response = self.client.post(reverse('orders:add_to_cart'), {
			'product_id': self.prod_a.pk, 'quantity': '1',
		})
		self.assertEqual(response.status_code, 302)
		cart = Cart.objects.get(user=self.user)
		self.assertEqual(cart.store_id, self.shop_a.pk)
		self.assertEqual(cart.items.count(), 1)

	def test_another_shop_is_refused_when_splits_off(self):
		CartItem.objects.create(cart=self.cart, product=self.prod_a, quantity=1, price=self.prod_a.price)
		with override_settings(SPLIT_ENABLED=False):
			response = self.client.post(reverse('orders:add_to_cart'), {
				'product_id': self.prod_b.pk, 'quantity': '1',
			})
		self.assertEqual(response.status_code, 302)
		cart = Cart.objects.get(user=self.user)
		self.assertEqual(cart.store_id, self.shop_a.pk)
		self.assertEqual(cart.items.count(), 1)

	def test_another_shop_switches_silently_when_splits_on(self):
		CartItem.objects.create(cart=self.cart, product=self.prod_a, quantity=1, price=self.prod_a.price)
		with override_settings(SPLIT_ENABLED=True):
			response = self.client.post(reverse('orders:add_to_cart'), {
				'product_id': self.prod_b.pk, 'quantity': '1',
			})
		self.assertEqual(response.status_code, 302)
		cart = Cart.objects.get(user=self.user)
		self.assertEqual(cart.store_id, self.shop_b.pk)
		self.assertEqual(cart.items.count(), 1)
		self.assertEqual(cart.items.first().product_id, self.prod_b.pk)

	def test_an_empty_unbound_cart_adopts_the_shop(self):
		self.cart.items.all().delete()
		self.cart.store = None
		self.cart.save(update_fields=['store'])
		response = self.client.post(reverse('orders:add_to_cart'), {
			'product_id': self.prod_b.pk, 'quantity': '1',
		})
		self.assertEqual(response.status_code, 302)
		self.cart.refresh_from_db()
		self.assertEqual(self.cart.store_id, self.shop_b.pk)

	def test_a_bound_but_empty_cart_switches(self):
		self.cart.items.all().delete()
		with override_settings(SPLIT_ENABLED=True):
			response = self.client.post(reverse('orders:add_to_cart'), {
				'product_id': self.prod_b.pk, 'quantity': '1',
			})
		self.assertEqual(response.status_code, 302)
		self.cart.refresh_from_db()
		self.assertEqual(self.cart.store_id, self.shop_b.pk)

	def test_no_cart_at_all_binds(self):
		self.cart.delete()
		response = self.client.post(reverse('orders:add_to_cart'), {
			'product_id': self.prod_b.pk, 'quantity': '1',
		})
		self.assertEqual(response.status_code, 302)
		cart = Cart.objects.get(user=self.user)
		self.assertEqual(cart.store_id, self.shop_b.pk)


@override_settings(VENDOR_MODE=True)
class CartStoreIntegrationTests(TestCase):
	def setUp(self):
		self.User = get_user_model()
		self.user = self.User.objects.create_user(username='shopper', password='password')
		self.client.force_login(self.user)
		self.shop_a = Store.objects.create(
			name='Shop A', owner=self.user, status=StoreStatus.ACTIVE,
		)
		self.shop_b = Store.objects.create(
			name='Shop B', owner=self.user, status=StoreStatus.ACTIVE,
		)
		self.cat_a = Category.objects.create(store=self.shop_a, name='Phones')
		self.cat_b = Category.objects.create(store=self.shop_b, name='Gadgets')
		self.prod_a = Product.objects.create(
			store=self.shop_a, name='Widget A', price=Decimal('10.00'),
			description='d', category=self.cat_a, stock=10,
		)
		self.prod_b = Product.objects.create(
			store=self.shop_b, name='Widget B', price=Decimal('20.00'),
			description='d', category=self.cat_b, stock=10,
		)

	def add(self, product, ajax=False, **extra):
		payload = {'product_id': product.pk, 'quantity': 1, **extra}
		headers = {'HTTP_X_REQUESTED_WITH': 'XMLHttpRequest'} if ajax else {}
		return self.client.post(
			reverse('orders:add_to_cart'), payload, **headers
		)

	def test_adding_binds_the_cart_to_that_shop(self):
		self.add(self.prod_a)
		cart = Cart.objects.get(user=self.user)
		self.assertEqual(cart.store_id, self.shop_a.pk)

	def test_adding_from_another_shop_does_not_silently_discard(self):
		self.add(self.prod_a)
		response = self.add(self.prod_b, ajax=True)
		payload = json.loads(response.content.decode())
		self.assertTrue(payload['cart_conflict'])
		self.assertEqual(payload['incoming_store_id'], self.shop_b.pk)

		cart = Cart.objects.get(user=self.user)
		self.assertEqual(cart.store_id, self.shop_a.pk)
		self.assertEqual([i.product_id for i in cart.items.all()], [self.prod_a.pk])

	def test_confirming_the_switch_replaces_the_cart(self):
		self.add(self.prod_a)
		self.add(self.prod_b, switch_cart='1')
		cart = Cart.objects.get(user=self.user)
		self.assertEqual(cart.store_id, self.shop_b.pk)
		self.assertEqual([i.product_id for i in cart.items.all()], [self.prod_b.pk])


@override_settings(VENDOR_MODE=True)
class CartClearingTests(TestCase):
	"""Only the lines actually ordered may be removed from a cart."""

	def setUp(self):
		self.User = get_user_model()
		self.user = self.User.objects.create_user(username='clearer', password='password')
		self.store = get_default_store()
		cat = Category.objects.create(store=self.store, name='Phones')
		self.prod_a = Product.objects.create(
			store=self.store, name='Ordered', price=Decimal('10.00'),
			description='d', category=cat, stock=10,
		)
		self.prod_b = Product.objects.create(
			store=self.store, name='Left Behind', price=Decimal('20.00'),
			description='d', category=cat, stock=10,
		)

	def test_ordering_clears_only_the_placed_lines(self):
		cart = Cart.objects.create(user=self.user, store=self.store)
		ordered = CartItem.objects.create(
			cart=cart, product=self.prod_a, quantity=1, price=Decimal('10.00'),
		)
		untouched = CartItem.objects.create(
			cart=cart, product=self.prod_b, quantity=1, price=Decimal('20.00'),
		)

		place_order_group(
			items=[ordered], payment_method='paystack', status='Processing',
			user=self.user, store=self.store, full_name='Buyer', phone='0',
			delivery_address='a', cart=cart,
		)

		remaining = [item.pk for item in Cart.objects.get(pk=cart.pk).items.all()]
		self.assertNotIn(ordered.pk, remaining)
		self.assertIn(untouched.pk, remaining)


@override_settings(VENDOR_MODE=True)
class DirectoryTests(TestCase):
	"""/stores/shops/ lists published shops and nothing else."""

	def setUp(self):
		self.User = get_user_model()
		self.owner = self.User.objects.create_user(username='dirowner', password='password')
		self.published = Store.objects.create(
			name='Published Shop', slug='published-shop', owner=self.owner,
			status=StoreStatus.ACTIVE, tagline='We sell things', is_listed_in_directory=True,
		)
		self.hidden = Store.objects.create(
			name='Hidden Shop', slug='hidden-shop', owner=self.owner,
			status=StoreStatus.ACTIVE, tagline='Not listed anywhere', is_listed_in_directory=False,
		)

	def directory(self, **params):
		return self.client.get(reverse('stores_platform:directory'), params)

	def test_a_listed_active_shop_appears(self):
		response = self.directory()
		self.assertContains(response, 'Published Shop')
		self.assertEqual(response.status_code, 200)

	def test_listing_is_opt_in(self):
		response = self.directory()
		self.assertNotContains(response, 'Hidden Shop')

	def test_a_suspended_shop_is_not_published(self):
		self.published.status = StoreStatus.SUSPENDED
		self.published.save()
		response = self.directory()
		self.assertNotContains(response, 'Published Shop')

	def test_a_draft_shop_is_not_published(self):
		self.published.status = StoreStatus.DRAFT
		self.published.save()
		self.assertNotContains(self.directory(), 'Published Shop')

	def test_a_shop_with_no_payout_setup_is_not_published(self):
		self.published.status = StoreStatus.PAYOUT_SETUP_PENDING
		self.published.save()
		self.assertNotContains(self.directory(), 'Published Shop')

	def test_suspending_a_shop_removes_it_from_the_cached_directory(self):
		"""The directory is cached, so the cache must be invalidated on change."""
		self.assertContains(self.directory(), 'Published Shop')
		self.published.status = StoreStatus.SUSPENDED
		self.published.save()
		self.assertNotContains(self.directory(), 'Published Shop')

	def test_the_search_finds_a_shop_by_tagline(self):
		response = self.directory(q='things')
		self.assertContains(response, 'Published Shop')

	def test_search_does_not_surface_a_hidden_shop_by_tagline(self):
		response = self.directory(q='listed')
		self.assertNotContains(response, 'Hidden Shop')


@override_settings(VENDOR_MODE=True)
class CatalogTests(TestCase):
	"""/stores/catalog/ browses across shops but only what has opted in."""

	def setUp(self):
		self.User = get_user_model()
		self.owner = self.User.objects.create_user(username='catowner', password='password')
		self.shop = Store.objects.create(
			name='Catalog Shop', slug='catalog-shop', owner=self.owner,
			status=StoreStatus.ACTIVE, is_listed_in_catalog=True,
		)
		self.unlisted_shop = Store.objects.create(
			name='Quiet Shop', slug='quiet-shop', owner=self.owner,
			status=StoreStatus.ACTIVE, is_listed_in_catalog=False,
		)
		self.category = Category.objects.create(store=self.shop, name='Gadgets')
		self.listed = Product.objects.create(
			store=self.shop, name='Listed Widget', price=Decimal('10.00'),
			description='d', category=self.category, stock=10,
		)
		self.hidden_product = Product.objects.create(
			store=self.shop, name='Hidden Gadget', price=Decimal('10.00'),
			description='d', category=self.category, stock=10, is_listed_in_catalog=False,
		)
		self.other_category = Category.objects.create(store=self.unlisted_shop, name='Gadgets')
		self.other_shop_product = Product.objects.create(
			store=self.unlisted_shop, name='Quiet Widget', price=Decimal('10.00'),
			description='d', category=self.other_category, stock=10,
		)

	def catalog(self, **params):
		return self.client.get(reverse('stores_platform:catalog'), params)

	def test_the_catalog_lists_an_opted_in_shops_products(self):
		self.assertContains(self.catalog(), 'Listed Widget')

	def test_an_opted_out_shop_is_absent(self):
		self.assertNotContains(self.catalog(), 'Quiet Widget')

	def test_a_per_product_opt_out_hides_only_that_product(self):
		response = self.catalog()
		self.assertNotContains(response, 'Hidden Gadget')
		self.assertContains(response, 'Listed Widget')

	def test_a_null_product_setting_inherits_the_shop(self):
		self.assertIsNone(self.listed.is_listed_in_catalog)

	def test_a_suspended_shop_disappears_from_the_catalog(self):
		self.shop.status = StoreStatus.SUSPENDED
		self.shop.save()
		self.assertNotContains(self.catalog(), 'Listed Widget')

	def test_clicking_a_product_lands_in_that_shops_own_url(self):
		response = self.catalog()
		self.assertContains(
			response,
			reverse('stores:shop_product_detail', args=[self.shop.slug, self.listed.slug]),
		)

	def test_the_catalog_carries_no_recommendation_widgets(self):
		"""A "you may also like" strip here would be cross-store by proximity."""
		body = self.catalog().content.decode().lower()
		for phrase in ('also like', 'also viewed', 'related products', 'more from'):
			self.assertNotIn(phrase, body)

	def test_catalog_search_spans_shops(self):
		second = Store.objects.create(
			name='Second Shop', slug='second-shop', owner=self.owner,
			status=StoreStatus.ACTIVE, is_listed_in_catalog=True,
		)
		cat = Category.objects.create(store=second, name='Tools')
		Product.objects.create(
			store=second, name='Findable Thing', price=Decimal('5.00'),
			description='d', category=cat, stock=2,
		)
		response = self.catalog(q='Findable')
		self.assertContains(response, 'Findable Thing')
		self.assertContains(response, 'Second Shop')

	def test_sample_products_are_excluded(self):
		Product.objects.create(
			store=self.shop, name='Sample Thing', price=Decimal('1.00'),
			description='d', category=self.category, stock=1, is_sample=True,
		)
		self.assertNotContains(self.catalog(), 'Sample Thing')


class StoreAuthorisationTests(TestCase):
	"""Vendor permission comes from StoreMembership, never from Store.owner.

	If any code ever consults store.owner for authorisation, the
	"StoreMembership is the only source" rule quietly becomes two rules.
	"""

	def setUp(self):
		self.User = get_user_model()
		self.User.objects.create_superuser(
			username='root', password='password', email='root@example.com',
		)
		self.outsider = self.User.objects.create_user(
			username='outsider', password='password',
		)

	def test_being_the_store_owner_alone_grants_no_membership(self):
		owner = self.User.objects.create_user(username='vendor', password='password')
		store = Store.objects.create(name='Vendor A', owner=owner)
		self.assertFalse(
			StoreMembership.objects.filter(user=owner, store=store).exists()
		)

	def test_a_user_with_no_membership_has_no_store_permissions(self):
		store = Store.objects.create(name='Vendor A', owner=self.outsider)
		self.assertFalse(
			StoreMembership.objects.filter(user=self.outsider, store=store).exists()
		)

	def test_membership_grants_permissions_regardless_of_who_owns_the_store(self):
		owner = self.User.objects.create_user(username='vendor2', password='password')
		staff = self.User.objects.create_user(username='staff2', password='password')
		store = Store.objects.create(name='Vendor B', owner=owner)
		membership = StoreMembership.objects.create(
			user=staff, store=store, role=StoreMembershipRole.OWNER,
		)
		self.assertTrue(membership.can('edit_products'))
		self.assertNotEqual(membership.user_id, store.owner_id)


class StoreStatusEventTests(TestCase):
	def setUp(self):
		self.User = get_user_model()
		self.admin = self.User.objects.create_superuser(
			username='root2', password='password', email='root2@example.com',
		)
		self.owner = self.User.objects.create_user(username='vendor3', password='password')
		self.store = Store.objects.create(name='Vendor A', owner=self.owner)

	def test_suspension_records_who_and_why(self):
		StoreStatusEvent.objects.create(
			store=self.store,
			from_status=StoreStatus.ACTIVE,
			to_status=StoreStatus.SUSPENDED,
			actor=self.admin,
			note='Chargeback rate',
		)
		event = self.store.status_events.get()
		self.assertEqual(event.to_status, StoreStatus.SUSPENDED)
		self.assertEqual(event.actor_id, self.admin.pk)
		self.assertEqual(event.note, 'Chargeback rate')

	def test_events_survive_the_actor_being_removed(self):
		StoreStatusEvent.objects.create(
			store=self.store, from_status='', to_status=StoreStatus.APPROVED,
			actor=self.admin,
		)
		self.admin.delete()
		self.assertTrue(StoreStatusEvent.objects.filter(store=self.store).exists())


class OrderStoreTests(TestCase):
	def setUp(self):
		self.User = get_user_model()
		self.user = self.User.objects.create_user(username='ordered', password='password')
		self.store = get_default_store()
		self.category = Category.objects.create(store=self.store, name='Phones')
		self.product = Product.objects.create(
			store=self.store, name='Phone', price=Decimal('10.00'),
			description='d', category=self.category, stock=5,
		)

	def test_orders_require_a_store(self):
		with self.assertRaises(IntegrityError):
			with transaction.atomic():
				Order.objects.create(
					user=self.user, full_name='No Store', phone='0', delivery_address='a',
				)

	def test_payment_transactions_require_a_store(self):
		with self.assertRaises(IntegrityError):
			with transaction.atomic():
				PaymentTransaction.objects.create(
					reference='no-store-ref', store=None, amount=Decimal('1.00'),
					currency='NGN', status='success', payment_method='card',
				)

	def test_an_order_cannot_be_removed_by_deleting_its_store(self):
		order = Order.objects.create(
			store=self.store, user=self.user, full_name='Buyer',
			phone='0', delivery_address='a', total=Decimal('10.00'),
		)
		with self.assertRaises(Exception):
			with transaction.atomic():
				self.store.delete()
		self.assertTrue(Order.objects.filter(pk=order.pk).exists())

	def test_a_payment_transaction_takes_its_store_from_the_order(self):
		other = Store.objects.create(name='Vendor B', owner=self.user)
		order = Order.objects.create(
			store=self.store, user=self.user, full_name='Buyer',
			phone='0', delivery_address='a', total=Decimal('10.00'),
		)
		txn = PaymentTransaction.objects.create(
			reference='mismatched-store', store=other, order=order,
			amount=Decimal('10.00'), currency='NGN', status='success',
		)
		txn.refresh_from_db()
		self.assertEqual(txn.store_id, self.store.pk)

	def test_an_unlinked_payment_transaction_keeps_its_own_store(self):
		txn = PaymentTransaction.objects.create(
			reference='unlinked', store=self.store, order=None,
			amount=Decimal('10.00'), currency='NGN', status='success',
		)
		txn.refresh_from_db()
		self.assertEqual(txn.store_id, self.store.pk)
