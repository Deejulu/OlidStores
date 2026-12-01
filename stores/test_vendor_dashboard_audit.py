from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from orders.models import Order, OrderItem
from products.models import Category, Product

from .models import Store, StoreMembership, StoreStatus


@override_settings(VENDOR_MODE=True)
class VendorDashboardIsolationAuditTests(TestCase):
	def setUp(self):
		user_model = get_user_model()
		self.vendor = user_model.objects.create_user(
			username='scope-vendor-one',
			password='password',
		)
		self.other_vendor = user_model.objects.create_user(
			username='scope-vendor-two',
			password='password',
		)
		self.store = Store.objects.create(
			name='Vendor One Shop',
			slug='vendor-one-shop',
			owner=self.vendor,
			status=StoreStatus.ACTIVE,
			bank_name='First Bank',
			account_number='1234567890',
			paystack_subaccount_code='SUB_FIRST',
		)
		self.other_store = Store.objects.create(
			name='Vendor Two Shop',
			slug='vendor-two-shop',
			owner=self.other_vendor,
			status=StoreStatus.ACTIVE,
			bank_name='Second Bank',
			account_number='0987654321',
			paystack_subaccount_code='SUB_SECOND',
		)
		StoreMembership.objects.create(user=self.vendor, store=self.store)
		StoreMembership.objects.create(user=self.other_vendor, store=self.other_store)
		self.product, self.order = self.make_product_order(
			self.store, 'Vendor One Product', 'buyer-one@example.test',
		)
		self.other_product, self.other_order = self.make_product_order(
			self.other_store, 'Vendor Two Secret Product', 'buyer-two-secret@example.test',
		)
		self.client.force_login(self.vendor)

	def make_product_order(self, store, product_name, email):
		category = Category.objects.create(store=store, name=f'{product_name} category')
		product = Product.objects.create(
			store=store,
			category=category,
			name=product_name,
			description='Test product',
			price=Decimal('25.00'),
			stock=5,
		)
		order = Order.objects.create(
			store=store,
			full_name='Buyer Name',
			phone='0700000000',
			email=email,
			delivery_address='Buyer delivery address',
			total=Decimal('25.00'),
			status='Processing',
		)
		OrderItem.objects.create(
			order=order,
			product=product,
			quantity=1,
			price=Decimal('25.00'),
		)
		return product, order

	def test_products_and_customer_list_are_limited_to_membership_shop(self):
		products = self.client.get(reverse('stores_vendor:products'))
		customers = self.client.get(reverse('stores_vendor:customers'))

		self.assertEqual(products.status_code, 200)
		self.assertContains(products, 'Vendor One Product')
		self.assertNotContains(products, 'Vendor Two Secret Product')
		self.assertEqual(customers.status_code, 200)
		self.assertContains(customers, 'Buyer Name')
		# This shop's own customer: the vendor holds the commercial relationship
		# and is entitled to reach them, so the contact details on the order are
		# shown. This replaced an earlier rule that kept them off the list and
		# reachable only through the order being fulfilled.
		self.assertContains(customers, 'buyer-one@example.test')
		self.assertContains(customers, '0700000000')
		# The other shop's customer is still nowhere on this page - not filtered
		# out, never queried.
		self.assertNotContains(customers, 'buyer-two-secret@example.test')
		self.assertNotContains(customers, 'Vendor Two Secret Product')

	def test_other_shops_product_and_order_are_404(self):
		product_response = self.client.get(
			reverse('stores_vendor:product_edit', args=[self.other_product.pk]),
		)
		order_response = self.client.get(
			reverse('stores_vendor:order_detail', args=[self.other_order.pk]),
		)

		self.assertEqual(product_response.status_code, 404)
		self.assertEqual(order_response.status_code, 404)

	def test_own_order_shows_only_its_fulfilment_contact_details(self):
		response = self.client.get(
			reverse('stores_vendor:order_detail', args=[self.order.pk]),
		)

		self.assertEqual(response.status_code, 200)
		self.assertContains(response, '0700000000')
		self.assertContains(response, 'Buyer delivery address')
		self.assertNotContains(response, 'buyer-two-secret@example.test')

	def test_foreign_shop_customer_and_payout_paths_are_404(self):
		for path in (
			f'/vendor/{self.other_store.slug}/customers/',
			f'/vendor/{self.other_store.slug}/payments/',
		):
			with self.subTest(path=path):
				response = self.client.get(path)
				self.assertEqual(response.status_code, 404)

	def test_payments_page_uses_membership_shop_even_with_foreign_query(self):
		response = self.client.get(
			reverse('stores_vendor:payments'),
			{'store': self.other_store.slug},
		)

		self.assertEqual(response.status_code, 200)
		self.assertContains(response, 'First Bank')
		self.assertNotContains(response, 'Second Bank')
		self.assertNotContains(response, '0987654321')
