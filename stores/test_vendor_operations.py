from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from orders.models import Order, OrderItem, OrderAuditLog
from products.models import Category, Product
from stores.models import Store, StoreMembership, StoreMembershipRole, StoreStatus


@override_settings(VENDOR_MODE=True)
class VendorOperationsTests(TestCase):
	def setUp(self):
		user_model = get_user_model()
		self.vendor = user_model.objects.create_user(
			username='operations-vendor', password='pw',
		)
		self.outsider = user_model.objects.create_user(
			username='operations-outsider', password='pw',
		)
		self.store = Store.objects.create(
			name='Operations Shop', slug='operations-shop',
			owner=self.vendor, status=StoreStatus.ACTIVE,
		)
		self.other_store = Store.objects.create(
			name='Other Operations Shop', slug='other-operations-shop',
			owner=self.outsider, status=StoreStatus.ACTIVE,
		)
		StoreMembership.objects.create(
			user=self.vendor, store=self.store, role=StoreMembershipRole.OWNER,
		)
		StoreMembership.objects.create(
			user=self.outsider, store=self.other_store, role=StoreMembershipRole.OWNER,
		)
		self.category = Category.objects.create(
			store=self.store, name='Existing category',
		)
		self.product = Product.objects.create(
			store=self.store, name='Operations item', description='Item',
			price=Decimal('12.00'), category=self.category, stock=8,
		)
		self.order = Order.objects.create(
			store=self.store, full_name='Buyer One', phone='0700000000',
			email='private-customer@example.test',
			delivery_address='1 Main Street', total=Decimal('24.00'),
			payment_method='pay_on_delivery', status='Processing',
		)
		self.order_item = OrderItem.objects.create(
			order=self.order, product=self.product, quantity=2,
			price=Decimal('12.00'),
		)
		self.client.force_login(self.vendor)


class VendorCategoryTests(VendorOperationsTests):
	def test_vendor_can_create_category_for_own_store(self):
		response = self.client.post(
			reverse('stores_vendor:category_create'),
			{'name': 'New Vendor Category', 'description': 'A new category'},
		)
		self.assertRedirects(response, reverse('stores_vendor:categories'))
		category = Category.objects.get(name='New Vendor Category')
		self.assertEqual(category.store_id, self.store.pk)
		self.assertTrue(category.slug)

	def test_new_vendor_category_can_be_used_for_first_product(self):
		category = Category.objects.create(store=self.store, name='First category')
		response = self.client.post(
			reverse('stores_vendor:product_create'),
			{
				'name': 'First product',
				'description': 'First product description',
				'price': '15.00',
				'stock': '5',
				'reorder_level': '1',
				'size': 'medium',
				'category': str(category.pk),
			},
		)
		self.assertRedirects(response, reverse('stores_vendor:products'))
		product = Product.objects.get(name='First product')
		self.assertEqual(product.store_id, self.store.pk)
		self.assertEqual(product.category_id, category.pk)

	def test_vendor_cannot_edit_or_delete_another_stores_category(self):
		other_category = Category.objects.create(
			store=self.other_store, name='Private category',
		)
		for route, args in (
			('category_edit', (other_category.pk,)),
			('category_delete', (other_category.pk,)),
		):
			response = self.client.post(
				reverse(f'stores_vendor:{route}', args=args),
				{'name': 'Changed'},
			)
			self.assertEqual(response.status_code, 404)
		other_category.refresh_from_db()
		self.assertEqual(other_category.name, 'Private category')

	def test_category_in_use_by_a_product_cannot_be_deleted(self):
		response = self.client.post(
			reverse('stores_vendor:category_delete', args=[self.category.pk]),
		)
		self.assertRedirects(response, reverse('stores_vendor:categories'))
		self.assertTrue(Category.objects.filter(pk=self.category.pk).exists())

	def test_vendor_category_list_only_contains_own_categories(self):
		Category.objects.create(store=self.other_store, name='Rival category')
		response = self.client.get(reverse('stores_vendor:categories'))
		self.assertContains(response, 'Existing category')
		self.assertNotContains(response, 'Rival category')


class VendorFulfillmentTests(VendorOperationsTests):
	def test_vendor_can_ship_own_processing_order_and_record_tracking(self):
		response = self.client.post(
			reverse('stores_vendor:order_ship', args=[self.order.pk]),
			{'tracking_number': 'TRACK-123'},
		)
		self.assertRedirects(
			response,
			reverse('stores_vendor:order_detail', args=[self.order.pk]),
		)
		self.order.refresh_from_db()
		self.product.refresh_from_db()
		self.assertEqual(self.order.status, 'Shipped')
		self.assertEqual(self.order.tracking_number, 'TRACK-123')
		self.assertIsNotNone(self.order.shipped_at)
		self.assertEqual(self.product.stock, 6)
		self.assertTrue(
			OrderAuditLog.objects.filter(
				order=self.order, action='stock_reduction',
			).exists()
		)

	def test_vendor_cannot_ship_another_stores_order(self):
		other_order = Order.objects.create(
			store=self.other_store, full_name='Other Buyer', phone='0700000001',
			delivery_address='Other address', total=Decimal('5.00'),
			status='Processing',
		)
		response = self.client.post(
			reverse('stores_vendor:order_ship', args=[other_order.pk]),
			{'tracking_number': 'TRACK-OTHER'},
		)
		self.assertEqual(response.status_code, 404)
		other_order.refresh_from_db()
		self.assertEqual(other_order.status, 'Processing')

	def test_vendor_cannot_skip_order_to_shipped_from_pending(self):
		self.order.status = 'Pending'
		self.order.save(update_fields=['status'])
		response = self.client.post(
			reverse('stores_vendor:order_ship', args=[self.order.pk]),
			{'tracking_number': ''},
		)
		self.assertRedirects(
			response,
			reverse('stores_vendor:order_detail', args=[self.order.pk]),
		)
		self.order.refresh_from_db()
		self.assertEqual(self.order.status, 'Pending')

	def test_tracking_number_length_is_validated(self):
		response = self.client.post(
			reverse('stores_vendor:order_ship', args=[self.order.pk]),
			{'tracking_number': 'x' * 101},
		)
		self.assertRedirects(
			response,
			reverse('stores_vendor:order_detail', args=[self.order.pk]),
		)
		self.order.refresh_from_db()
		self.assertEqual(self.order.status, 'Processing')


class VendorShopPresentationTests(VendorOperationsTests):
	def test_vendor_order_detail_does_not_show_customer_email(self):
		response = self.client.get(
			reverse('stores_vendor:order_detail', args=[self.order.pk]),
		)
		self.assertEqual(response.status_code, 200)
		self.assertNotContains(response, 'private-customer@example.test')

	def test_shop_page_points_at_the_platform_returns_policy(self):
		"""A vendor no longer writes the returns promise customers read.

		Kept as a test rather than deleted because the block it used to render
		was the only place a shop could state its own terms: if a per-shop policy
		ever comes back, this fails.
		"""
		self.store.return_policy = 'Returns accepted within seven days.'
		self.store.save(update_fields=['return_policy'])
		response = self.client.get(
			reverse('stores:shop_home', args=[self.store.slug]),
		)
		self.assertContains(response, reverse('core:returns_policy'))
		self.assertNotContains(response, 'Returns accepted within seven days.')
