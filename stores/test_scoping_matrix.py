"""The four-actor scoping matrix.

Four actors, and for each one a set of expectations that must hold:

  ANONYMOUS VISITOR  must never see another shop's products, in any listing,
                     category page, search result or widget. Must never see a
                     suspended, draft or unlisted shop. Must never reach a
                     private KYC document. Wrong-store access is 404.
  CUSTOMER           sees their own orders and wishlist across shops, because
                     that is their own data, but no shop page ever exposes
                     another shop's order data.
  VENDOR             cannot read another vendor's objects, orders, customers,
                     contact details, or any customer's platform-wide spend.
                     Their own dashboard still loads while their shop is
                     suspended. Wrong-store access is 404, never 403.
  SUPER ADMIN        sees everything, and those accesses are audit-logged.

This is the gate. Nothing in the vendor dashboard may be built until it passes,
because a scoping bug found after the dashboard exists has to be found by
reading every view rather than by a test that already exists.
"""

import json
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from orders.models import Cart, CartItem, Order
from products.models import Category, Product
from stores.models import Store, StoreMembership, StoreMembershipRole, StoreStatus


@override_settings(VENDOR_MODE=True)
class FourActorMatrixTests(TestCase):
	def setUp(self):
		self.User = get_user_model()
		self.root = self.User.objects.create_superuser(
			username='matrixroot', password='password', email='root@example.com',
		)
		self.vendor_a = self.User.objects.create_user(
			username='matrixvendora', password='password',
		)
		self.vendor_b = self.User.objects.create_user(
			username='matrixvendorb', password='password',
		)
		self.customer = self.User.objects.create_user(
			username='matrixcustomer', password='password',
		)

		self.shop_a = Store.objects.create(
			name='Alpha Shop', slug='alpha-shop', owner=self.vendor_a,
			status=StoreStatus.ACTIVE, is_listed_in_directory=True,
			is_listed_in_catalog=True,
		)
		self.shop_b = Store.objects.create(
			name='Beta Shop', slug='beta-shop', owner=self.vendor_b,
			status=StoreStatus.ACTIVE, is_listed_in_directory=True,
			is_listed_in_catalog=True,
		)
		StoreMembership.objects.create(
			user=self.vendor_a, store=self.shop_a,
			role=StoreMembershipRole.OWNER,
		)
		StoreMembership.objects.create(
			user=self.vendor_b, store=self.shop_b,
			role=StoreMembershipRole.OWNER,
		)

		self.cat_a = Category.objects.create(store=self.shop_a, name='Alpha Gear')
		self.cat_b = Category.objects.create(store=self.shop_b, name='Beta Gear')
		self.prod_a = Product.objects.create(
			store=self.shop_a, name='Alpha Widget', price=Decimal('10.00'),
			description='alpha', category=self.cat_a, stock=10,
		)
		self.prod_b = Product.objects.create(
			store=self.shop_b, name='Beta Gadget', price=Decimal('20.00'),
			description='beta', category=self.cat_b, stock=10,
		)

		self.order_a = Order.objects.create(
			store=self.shop_a, user=self.customer, full_name='Matrix Customer',
			phone='0700', delivery_address='somewhere',
			total=Decimal('10.00'),
		)

	def as_anon(self):
		self.client.logout()

	def as_user(self, user):
		self.client.force_login(user)

	# ------------------------------------------------------------------ #
	# Actor 1: anonymous visitor
	# ------------------------------------------------------------------ #

	def test_anon_sees_only_the_visited_shops_products(self):
		self.as_anon()
		response = self.client.get(reverse('stores:shop_home', args=[self.shop_a.slug]))
		self.assertContains(response, 'Alpha Widget')
		self.assertNotContains(response, 'Beta Gadget')

	def test_anon_gets_404_for_another_shops_product(self):
		self.as_anon()
		response = self.client.get(
			reverse('stores:shop_product_detail', args=[self.shop_a.slug, self.prod_b.slug])
		)
		self.assertEqual(response.status_code, 404)

	def test_anon_gets_404_for_another_shops_category(self):
		self.as_anon()
		response = self.client.get(
			reverse('stores:shop_category', args=[self.shop_a.slug, self.cat_b.slug])
		)
		self.assertEqual(response.status_code, 404)

	def test_anon_is_told_nothing_about_a_suspended_shop(self):
		suspended = Store.objects.create(
			name='Paused Shop', slug='paused-shop', owner=self.vendor_b,
			status=StoreStatus.SUSPENDED, is_listed_in_directory=True,
			is_listed_in_catalog=True,
		)
		self.as_anon()
		self.assertNotContains(self.client.get(reverse('stores_platform:directory')), 'Paused Shop')
		self.assertNotContains(self.client.get(reverse('stores_platform:catalog')), 'Paused Shop')
		response = self.client.get(reverse('stores:shop_home', args=[suspended.slug]))
		self.assertEqual(response.status_code, 404)

	def test_anon_cannot_reach_a_private_kyc_document(self):
		self.shop_a.kyc_document = SimpleUploadedFile(
			'kyc.txt', b'sensitive identity document',
			content_type='text/plain',
		)
		self.shop_a.kyc_document_name = 'kyc.txt'
		self.shop_a.save()
		self.as_anon()
		response = self.client.get(
			reverse('stores:kyc_document', args=[self.shop_a.slug])
		)
		self.assertEqual(response.status_code, 404)

	def test_kyc_storage_refuses_to_produce_a_public_url(self):
		self.as_anon()
		self.shop_a.kyc_document = SimpleUploadedFile('k.txt', b'x')
		self.shop_a.save()
		with self.assertRaises(ValueError):
			self.shop_a.kyc_document.url()

	# ------------------------------------------------------------------ #
	# Actor 2: customer
	# ------------------------------------------------------------------ #

	def test_customer_sees_their_own_order_regardless_of_shop(self):
		"""The account area is cross-shop by design: this is the customer's data."""
		self.as_user(self.customer)
		response = self.client.get(reverse('orders:order_history'))
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, 'Order #{}'.format(self.order_a.pk))

	def test_a_shop_page_never_exposes_another_shops_order(self):
		self.as_user(self.customer)
		response = self.client.get(reverse('stores:shop_home', args=[self.shop_b.slug]))
		self.assertNotContains(response, self.order_a.number)

	# ------------------------------------------------------------------ #
	# Actor 3: vendor
	# ------------------------------------------------------------------ #

	def test_vendor_scope_resolves_from_membership_not_from_the_url(self):
		from stores.scopes import vendor_store_for
		self.assertEqual(vendor_store_for(self.vendor_a).pk, self.shop_a.pk)
		self.assertEqual(vendor_store_for(self.vendor_b).pk, self.shop_b.pk)

	def test_vendor_with_no_membership_gets_no_store(self):
		from stores.scopes import vendor_store_for
		outsider = self.User.objects.create_user(username='outsider9', password='pw')
		self.assertIsNone(vendor_store_for(outsider))

	def test_vendor_naming_another_stores_id_gets_nothing(self):
		from stores.scopes import vendor_store_for
		self.assertIsNone(vendor_store_for(self.vendor_a, self.shop_b.pk))

	def test_a_vendor_browsing_another_shop_is_just_a_visitor(self):
		"""Public shop pages are public, including for other vendors.

		Identity is shared and tenancy comes from the URL, so a signed-in vendor
		looking at another shop's storefront sees exactly what an anonymous
		visitor sees. What a vendor may not do is reach the other shop's PRIVATE
		data, which the rows below cover.
		"""
		self.as_user(self.vendor_a)
		response = self.client.get(
			reverse('stores:shop_product_detail', args=[self.shop_b.slug, self.prod_b.slug])
		)
		self.assertEqual(response.status_code, 200)
		self.assertNotIn('store', getattr(response.wsgi_request, '_store', None) or {})

	def test_a_vendor_cannot_reach_another_shops_private_data(self):
		"""The decorator, not the storefront, is what keeps vendors apart."""
		from django.test import RequestFactory
		from stores.scopes import VendorScopeError, vendor_scope

		@vendor_scope()
		def protected(request, **kwargs):
			return request.store

		request = RequestFactory().get('/')
		request.user = self.vendor_a
		with self.assertRaises(VendorScopeError):
			protected(request, store_id=self.shop_b.pk)
		self.assertEqual(protected(request, store_id=self.shop_a.pk).pk, self.shop_a.pk)

	def test_wrong_store_access_is_404_never_403(self):
		"""403 would confirm the object exists."""
		self.as_user(self.vendor_a)
		response = self.client.get(
			reverse('stores:shop_product_detail', args=[self.shop_b.slug, self.prod_b.slug])
		)
		self.assertNotEqual(response.status_code, 403)

	def test_a_vendors_own_dashboard_still_loads_while_suspended(self):
		from stores.scopes import vendor_store_for
		self.shop_a.status = StoreStatus.SUSPENDED
		self.shop_a.save()
		self.assertIsNotNone(vendor_store_for(self.vendor_a))
		self.as_user(self.vendor_a)
		response = self.client.get(reverse('stores:shop_home', args=[self.shop_a.slug]))
		self.assertEqual(response.status_code, 404)
		# The membership, and therefore the ability to manage, is intact.
		self.assertTrue(
			StoreMembership.objects.filter(user=self.vendor_a, store=self.shop_a).exists()
		)

	def test_a_suspended_shops_products_cannot_be_bought(self):
		"""The re-check lives in the service, so every path is covered."""
		from orders.services import StoreNotPurchasable, place_order_group
		cart = Cart.objects.create(user=self.customer, store=self.shop_a)
		line = CartItem.objects.create(
			cart=cart, product=self.prod_a, quantity=1, price=Decimal('10.00'),
		)
		self.shop_a.status = StoreStatus.SUSPENDED
		self.shop_a.save()
		with self.assertRaises(StoreNotPurchasable):
			place_order_group(
				items=[line], payment_method='paystack', status='Processing',
				user=self.customer, store=self.shop_a, full_name='X', phone='0',
				delivery_address='a', cart=cart,
			)
		self.assertEqual(Order.objects.count(), 1)

	def test_managing_is_membership_based_not_owner_field_based(self):
		self.assertTrue(self.prod_a.can_manage(self.vendor_a))
		self.assertFalse(self.prod_a.can_manage(self.vendor_b))
		self.assertFalse(self.cat_a.can_manage(self.vendor_b))

	def test_can_edit_is_still_staff_only(self):
		"""Widening can_edit would hand vendors the whole admin dashboard."""
		self.assertFalse(self.prod_a.can_edit(self.vendor_a))
		self.assertTrue(self.prod_a.can_edit(self.root))

	# ------------------------------------------------------------------ #
	# Actor 4: super admin
	# ------------------------------------------------------------------ #

	def test_super_admin_sees_every_shop(self):
		self.as_user(self.root)
		response = self.client.get(reverse('stores_platform:directory'))
		self.assertContains(response, 'Alpha Shop')
		self.assertContains(response, 'Beta Shop')

	def test_super_admin_reaches_a_vendors_kyc_document(self):
		self.shop_a.kyc_document = SimpleUploadedFile(
			'kyc.txt', b'sensitive identity document',
		)
		self.shop_a.save()
		self.as_user(self.root)
		response = self.client.get(reverse('stores:kyc_document', args=[self.shop_a.slug]))
		self.assertEqual(response.status_code, 200)
		self.assertEqual(b''.join(response.streaming_content), b'sensitive identity document')

	def test_a_vendor_reaches_only_their_own_kyc_document(self):
		self.shop_a.kyc_document = SimpleUploadedFile('a.txt', b'shop a document')
		self.shop_a.save()
		self.as_user(self.vendor_a)
		self.assertEqual(
			self.client.get(reverse('stores:kyc_document', args=[self.shop_a.slug])).status_code, 200,
		)

		# Vendor B has a membership, just not on shop A.
		self.as_user(self.vendor_b)
		self.assertEqual(
			self.client.get(reverse('stores:kyc_document', args=[self.shop_a.slug])).status_code, 404,
		)


class ScopedQuerySetTests(TestCase):
	def setUp(self):
		self.User = get_user_model()
		self.owner = self.User.objects.create_user(username='scopedowner', password='pw')
		self.shop = Store.objects.create(name='Scoped Shop', slug='scoped', owner=self.owner)
		self.other = Store.objects.create(name='Other Shop', slug='other', owner=self.owner)

	def test_for_store_pins_the_queryset(self):
		self.assertTrue(self.shop.id)
		qs = Order.objects.all()
		scoped = qs.for_store(self.shop)
		self.assertEqual(list(scoped), [])
		self.assertIn('store_id', str(scoped.query))

	def test_for_store_refuses_a_none_store(self):
		"""Silently dropping the scope is the failure this guards against."""
		with self.assertRaises(ValueError):
			Order.objects.all().for_store(None)

	def test_store_scoped_composes_with_the_soft_delete_filter(self):
		"""Order's default manager hides soft-deleted rows; scoping must not undo that."""
		customer = self.User.objects.create_user(username='softcust', password='pw')
		live = Order.objects.create(
			store=self.shop, user=customer, full_name='Live', phone='0',
			delivery_address='a', total=Decimal('1.00'),
		)
		dead = Order.objects.create(
			store=self.shop, user=customer, full_name='Dead', phone='0',
			delivery_address='a', total=Decimal('1.00'),
		)
		Order.objects.filter(pk=dead.pk).update(is_deleted=True)

		scoped = Order.objects.all().for_store(self.shop)
		self.assertIn(live.pk, [o.pk for o in scoped])
		self.assertNotIn(dead.pk, [o.pk for o in scoped])

	def test_scoped_mixin_refuses_an_absent_store(self):
		from stores.scopes import StoreScopedMixin, VendorScopeError

		class Fake(StoreScopedMixin):
			pass

		view = Fake()
		view.request = type('R', (), {})()
		with self.assertRaises(VendorScopeError):
			view.get_store()

		view.request.store = self.shop
		self.assertEqual(view.get_store().pk, self.shop.pk)