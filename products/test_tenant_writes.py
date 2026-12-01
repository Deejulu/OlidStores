"""Cross-tenant writes through the cart and the product form.

Three of the defects these cover are ones a unit test per module could not
see, because the failure was in the wire format between two layers:

  - the shop product page posted `variant_id` while the cart view read
    `variant`, so a chosen variant was silently dropped and the base price
    charged;
  - the variant was not checked against the product it was submitted with, so
    another product's variant could be attached;
  - the product lookup was unscoped, so a crafted POST could add any shop's
    product regardless of whether that shop was open;
  - the product form offered every category, so a vendor could attach another
    shop's category to their own product.

Each is asserted by submitting the hostile value, not by reading the code.
"""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from orders.models import Cart, CartItem, Order, OrderItem
from products.forms import ProductForm
from products.models import Category, Product, ProductVariant
from stores.models import Store, StoreMembership, StoreMembershipRole, StoreStatus
from stores.utils import get_default_store

LIT = override_settings(VENDOR_MODE=True)


class VariantPurchaseTests(TestCase):
	"""The variant a customer picks must survive to the order."""

	def setUp(self):
		User = get_user_model()
		self.vendor = User.objects.create_user(username='varvendor', password='pw')
		self.customer = User.objects.create_user(username='varcustomer', password='pw')
		self.shop = Store.objects.create(
			name='Variant Shop', slug='variant-shop', owner=self.vendor,
			status=StoreStatus.ACTIVE,
		)
		StoreMembership.objects.create(
			user=self.vendor, store=self.shop, role=StoreMembershipRole.OWNER,
		)
		self.category = Category.objects.create(store=self.shop, name='Variant')
		self.product = Product.objects.create(
			store=self.shop, name='Variant Widget', price=Decimal('10000.00'),
			description='d', category=self.category, stock=10, size='medium',
		)
		self.small = ProductVariant.objects.create(
			product=self.product, name='Small', additional_price=Decimal('0'), stock=4,
		)
		self.large = ProductVariant.objects.create(
			product=self.product, name='Large', additional_price=Decimal('2500.00'), stock=2,
		)
		self.client.force_login(self.customer)

	def test_the_shop_page_posts_the_field_the_cart_actually_reads(self):
		with LIT:
			page = self.client.get(
				reverse('stores:shop_product_detail', args=[self.shop.slug, self.product.slug])
			)
		body = page.content.decode()
		self.assertIn('name="variant_id"', body)
		self.assertIn(f'value="{self.large.pk}"', body)

	def test_a_chosen_variant_reaches_the_cart_at_the_right_price(self):
		"""variant_id must be honoured, not silently dropped."""
		response = self.client.post(reverse('orders:add_to_cart'), {
			'product_id': self.product.pk,
			'variant_id': self.large.pk,
			'quantity': '1',
		})
		self.assertEqual(response.status_code, 302)
		item = CartItem.objects.get()
		self.assertEqual(item.variant_id, self.large.pk)
		self.assertEqual(item.price, Decimal('12500.00'))

	def test_the_legacy_field_name_still_works(self):
		response = self.client.post(reverse('orders:add_to_cart'), {
			'product_id': self.product.pk,
			'variant': self.small.pk,
			'quantity': '1',
		})
		self.assertEqual(response.status_code, 302)
		self.assertEqual(CartItem.objects.get().variant_id, self.small.pk)

	def test_the_variant_survives_checkout_onto_the_order(self):
		self.client.post(reverse('orders:add_to_cart'), {
			'product_id': self.product.pk,
			'variant_id': self.large.pk,
			'quantity': '1',
		})
		cart = Cart.objects.get(user=self.customer)
		from delivery.services import calculate
		quote = calculate(cart.items.all(), 'Delta', 'Warri South', '', store=self.shop)
		amount_kobo = int(round(float(cart.total_price() + (quote.amount or 0)) * 100))

		from unittest import mock
		with mock.patch('orders.views._verify_paystack_reference') as verify:
			verify.return_value = {
				'status': True,
				'data': {
					'status': 'success', 'amount': amount_kobo,
					'currency': 'NGN', 'reference': 'VAR-REF-1',
				},
			}
			paid = self.client.post(reverse('orders:checkout'), {
				'payment_method': 'paystack',
				'paystack_reference': 'VAR-REF-1',
				'full_name': 'Variant Buyer',
				'phone': '07000000000',
				'email': 'variant@example.com',
				'delivery_address': '1 Test Road',
				'delivery_state': 'Delta',
				'delivery_lga': 'Warri South',
			})
		self.assertIn('confirmation', paid.url)
		line = OrderItem.objects.get()
		self.assertEqual(line.variant_id, self.large.pk)
		self.assertEqual(line.price, Decimal('12500.00'))

	def test_another_products_variant_is_refused(self):
		"""A variant belongs to one product; the wire is not trusted."""
		other_product = Product.objects.create(
			store=self.shop, name='Other Widget', price=Decimal('500.00'),
			description='d', category=self.category, stock=5,
		)
		foreign_variant = ProductVariant.objects.create(
			product=other_product, name='Foreign', additional_price=Decimal('9999.00'),
			stock=5,
		)
		self.client.post(reverse('orders:add_to_cart'), {
			'product_id': self.product.pk,
			'variant_id': foreign_variant.pk,
			'quantity': '1',
		})
		item = CartItem.objects.get()
		self.assertIsNone(
			item.variant_id,
			'another product variant was attached to this product',
		)
		self.assertEqual(item.price, Decimal('10000.00'))


class CartGateTests(TestCase):
	"""A crafted POST must not be a way around the storefront."""

	def setUp(self):
		User = get_user_model()
		self.customer = User.objects.create_user(username='gatecustomer', password='pw')
		self.shop = Store.objects.create(
			name='Paused Shop', slug='gate-paused', owner=self.customer,
			status=StoreStatus.SUSPENDED,
		)
		self.category = Category.objects.create(store=self.shop, name='Paused')
		self.product = Product.objects.create(
			store=self.shop, name='Paused Widget', price=Decimal('100.00'),
			description='d', category=self.category, stock=10,
		)
		self.client.force_login(self.customer)

	def test_a_paused_shops_product_cannot_be_added_by_posting_its_id(self):
		response = self.client.post(reverse('orders:add_to_cart'), {
			'product_id': self.product.pk, 'quantity': '1',
		})
		self.assertEqual(response.status_code, 302)
		self.assertFalse(CartItem.objects.exists(), 'a paused product entered the basket')

	def test_the_ajax_path_reports_the_refusal(self):
		response = self.client.post(
			reverse('orders:add_to_cart'),
			{'product_id': self.product.pk, 'quantity': '1'},
			headers={'x-requested-with': 'XMLHttpRequest'},
		)
		self.assertFalse(CartItem.objects.exists())
		self.assertNotEqual(response.status_code, 200)


@override_settings(VENDOR_MODE=True)
class ProductFormCategoryScopeTests(TestCase):
	"""A vendor may only file a product under categories in their own shop."""

	def setUp(self):
		User = get_user_model()
		self.vendor = User.objects.create_user(username='formvendor', password='pw')
		self.shop = Store.objects.create(
			name='Form Shop', slug='form-shop', owner=self.vendor,
			status=StoreStatus.ACTIVE,
		)
		self.rival = Store.objects.create(
			name='Rival Form Shop', slug='rival-form-shop', owner=self.vendor,
			status=StoreStatus.ACTIVE,
		)
		StoreMembership.objects.create(
			user=self.vendor, store=self.shop, role=StoreMembershipRole.OWNER,
		)
		self.my_category = Category.objects.create(store=self.shop, name='Mine')
		self.rival_category = Category.objects.create(store=self.rival, name='Theirs')
		self.client.force_login(self.vendor)

	def _payload(self, **overrides):
		payload = {
			'name': 'Filed Product',
			'description': 'd',
			'price': '1000.00',
			'stock': '5',
			'reorder_level': '2',
			'size': 'medium',
			'category': self.my_category.pk,
		}
		payload.update(overrides)
		return payload

	def test_the_form_only_offers_the_vendors_own_categories(self):
		form = ProductForm(store=self.shop)
		offered = form.fields['category'].queryset
		self.assertIn(self.my_category, offered)
		self.assertNotIn(
			self.rival_category, offered,
			'another shop category was offered in the vendor form',
		)

	def test_a_vendor_cannot_file_under_another_shops_category(self):
		response = self.client.post(
			reverse('stores_vendor:product_create'),
			self._payload(category=self.rival_category.pk),
		)
		self.assertEqual(response.status_code, 200, 'the form accepted a foreign category')
		self.assertFalse(
			Product.objects.filter(name='Filed Product').exists(),
			'a product was created under another shop category',
		)

	def test_the_vendors_own_category_still_works(self):
		with LIT:
			response = self.client.post(
				reverse('stores_vendor:product_create'), self._payload()
			)
		self.assertEqual(response.status_code, 302)
		product = Product.objects.get(name='Filed Product')
		self.assertEqual(product.store_id, self.shop.pk)
		self.assertEqual(product.category_id, self.my_category.pk)

	def test_editing_cannot_move_a_product_to_another_shops_category(self):
		with LIT:
			self.client.post(reverse('stores_vendor:product_create'), self._payload())
		product = Product.objects.get(name='Filed Product')
		with LIT:
			response = self.client.post(
				reverse('stores_vendor:product_edit', args=[product.id]),
				self._payload(name='Filed Product', category=self.rival_category.pk),
			)
		self.assertEqual(response.status_code, 200)
		product.refresh_from_db()
		self.assertEqual(product.category_id, self.my_category.pk)

	def test_the_legacy_admin_form_keeps_every_category(self):
		"""The platform admin configures the shared taxonomy, so it needs all of it."""
		form = ProductForm()
		self.assertIn(self.rival_category, form.fields['category'].queryset)