"""End-to-end journey across every layer.

A unit test per module cannot catch a gap BETWEEN modules: a view that scopes
correctly against a queryset that was never scoped, or a template that reads a
context key nobody passes. This walks the whole thing the way a customer and a
vendor would, through the real views, so those gaps fail here.

			vendor opens a shop -> adds a product -> customer finds it in the catalog
			-> opens it in the shop -> adds to cart -> pays -> order exists
			-> vendor sees the order and the money owed -> admin sees identical numbers
			-> admin pauses the shop -> the customer can no longer reach it
			-> the vendor can still work -> reactivated

Runs on the test database, so it is repeatable and leaves nothing behind.
"""

from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from orders.models import Cart, CartItem, Order, OrderAuditLog
from products.models import Category, Product
from stores.ledger import ledger_for
from stores.models import (
			Store, StoreMembership, StoreMembershipRole, StoreStatus, StoreStatusEvent,
)
from stores.settings import commission_rate, set_commission_rate
from stores.utils import get_default_store

LIT = override_settings(VENDOR_MODE=True)


class EndToEndJourneyTests(TestCase):
	def setUp(self):
		User = get_user_model()
		self.vendor = User.objects.create_user(username='e2e_vendor', password='pw')
		self.customer = User.objects.create_user(username='e2e_customer', password='pw')
		self.root = User.objects.create_superuser(
			username='e2e_root', password='pw', email='e2e_root@example.com',
		)
		self.platform = get_default_store()

		self.shop = Store.objects.create(
			name='Flower House', slug='e2e-flower-house', owner=self.vendor,
			status=StoreStatus.ACTIVE, tagline='Fresh flowers, same day',
			about='A florist.', is_listed_in_directory=True,
			is_listed_in_catalog=True, show_contact_email=True,
			contact_email='hi@flowerhouse.example',
		)
		StoreMembership.objects.create(
			user=self.vendor, store=self.shop, role=StoreMembershipRole.OWNER,
			)
		self.category = Category.objects.create(store=self.shop, name='Bouquets')
		self.product = Product.objects.create(
			store=self.shop, name='Sunshine Bouquet', price=Decimal('15000.00'),
			description='Bright and cheerful.', category=self.category,
			stock=10, size='medium',
		)
		set_commission_rate('10.00')

		self.customer_client = self._client(self.customer)
		self.vendor_client = self._client(self.vendor)
		self.admin_client = self._client(self.root)

	def _client(self, user):
		client = self.client_class()
		client.force_login(user)
		return client

	# ------------------------------------------------------------------ #

	def test_a_customer_can_buy_from_a_vendor_shop_end_to_end(self):
		"""One test, whole journey: anything that breaks anywhere fails here."""
		# The shop is reachable, and only its own catalogue is on it.
		with LIT:
			home = self.customer_client.get(f'/shops/{self.shop.slug}/')
		self.assertEqual(home.status_code, 200)
		body = home.content.decode()
		self.assertIn('Flower House', body)
		self.assertIn('Sunshine Bouquet', body)

		# The catalog lists it, labelled with the shop, linking into the shop.
		with LIT:
			catalog = self.customer_client.get(reverse('stores_platform:catalog'))
		self.assertEqual(catalog.status_code, 200)
		catalog_body = catalog.content.decode()
		self.assertIn('Sunshine Bouquet', catalog_body)
		self.assertIn('Flower House', catalog_body)
		self.assertIn(
			reverse('stores:shop_product_detail', args=[self.shop.slug, self.product.slug]),
			catalog_body,
		)

		# Adding to the cart binds the cart to that shop.
		added = self.customer_client.post(reverse('orders:add_to_cart'), {
			'product_id': self.product.pk, 'quantity': '1',
		})
		self.assertEqual(added.status_code, 302)
		cart = Cart.objects.get(user=self.customer)
		self.assertEqual(cart.store_id, self.shop.pk)
		self.assertEqual(cart.items.count(), 1)

		# Another shop's product is refused when splits are off, accepted when on.
		other = Store.objects.create(
			name='Rival', slug='e2e-rival', owner=self.vendor, status=StoreStatus.ACTIVE,
		)
		other_cat = Category.objects.create(store=other, name='Rival Gear')
		other_product = Product.objects.create(
			store=other, name='Rival Widget', price=Decimal('99.00'),
			description='d', category=other_cat, stock=5,
		)
		with override_settings(SPLIT_ENABLED=False):
			refused = self.customer_client.post(
				reverse('orders:add_to_cart'),
				{'product_id': other_product.pk, 'quantity': '1'},
				headers={'x-requested-with': 'XMLHttpRequest'},
			)
		self.assertEqual(refused.status_code, 400)
		self.assertEqual(refused.json().get('success'), False)
		self.assertEqual(
			[item.product_id for item in Cart.objects.get(user=self.customer).items.all()],
			[self.product.pk],
		)

		# With splits on, the cart silently switches to the new shop.
		with override_settings(SPLIT_ENABLED=True):
			switched = self.customer_client.post(
				reverse('orders:add_to_cart'),
				{'product_id': other_product.pk, 'quantity': '1'},
				headers={'x-requested-with': 'XMLHttpRequest'},
			)
		self.assertEqual(switched.status_code, 200)
		cart = Cart.objects.get(user=self.customer)
		self.assertEqual(cart.store_id, other.pk)
		self.assertEqual(cart.items.count(), 1)
		self.assertEqual(cart.items.first().product_id, other_product.pk)

		# Reset the cart back to the original shop for the rest of this test.
		cart.items.all().delete()
		cart.store = self.shop
		cart.save(update_fields=['store'])
		CartItem.objects.create(cart=cart, product=self.product, quantity=1, price=self.product.price)

		# Paying creates the order in the right shop.
		reference = 'E2E-JOURNEY-REFERENCE'
		amount_kobo = int(round(float(cart.total_price() + self._delivery(cart)) * 100))
		with mock.patch('orders.views._verify_paystack_reference') as verify:
			verify.return_value = {
				'status': True,
				'data': {
					'status': 'success', 'amount': amount_kobo,
					'currency': 'NGN', 'reference': reference,
			},
			}
			paid = self.customer_client.post(reverse('orders:checkout'), {
				'payment_method': 'paystack',
				'paystack_reference': reference,
				'full_name': 'E2E Customer',
				'phone': '07000000000',
				'email': 'e2e_customer@example.com',
				'delivery_address': '1 Test Road',
				'delivery_state': 'Delta',
				'delivery_lga': 'Warri South',
			})
		self.assertEqual(paid.status_code, 302)
		self.assertIn('confirmation', paid.url)

		order = Order.objects.order_by('-id').first()
		self.assertEqual(order.store_id, self.shop.pk)
		self.assertEqual(order.payment_method, 'paystack')

		# The basket empties and stock moves exactly once.
		self.assertEqual(Cart.objects.get(user=self.customer).items.count(), 0)
		self.product.refresh_from_db()
		self.assertEqual(self.product.stock, 9)
		self.assertTrue(
			OrderAuditLog.objects.filter(order=order, action='stock_reduction').exists(),
			'no stock-reduction marker, so shipping would decrement again',
		)

		# The ledger, the vendor's dashboard and the admin's drill-down agree.
		summary = ledger_for(self.shop)
		self.assertEqual(summary.gross_goods, Decimal('15000.00'))
		self.assertEqual(summary.commission, Decimal('1500.00'))
		self.assertEqual(summary.net_owed, Decimal('13500.00'))
		self.assertEqual(summary.outstanding, Decimal('13500.00'))

		# The vendor dashboard is gated by VENDOR_MODE, so it is reached with
		# the flag on; the customer-facing shop pages above were reached with the
		# shop lit for the same reason.
		with LIT:
			vendor_page = self.vendor_client.get(reverse('stores_vendor:home'))
		self.assertEqual(vendor_page.status_code, 200)
		vendor_money = vendor_page.context['entitlement']
		self.assertEqual(vendor_money['gross_goods'], Decimal('15000.00'))
		self.assertEqual(vendor_money['outstanding'], Decimal('13500.00'))
		with LIT:
			admin_list = self.admin_client.get(reverse('stores_admin:admin_business_owners'))
			drilldown = self.admin_client.get(
				reverse('stores_admin:admin_store', args=[self.shop.slug])
			)
		self.assertEqual(admin_list.status_code, 200)
		self.assertIn('Flower House', admin_list.content.decode())
		self.assertEqual(drilldown.context['entitlement']['outstanding'], Decimal('13500.00'))

		# The vendor can write, and only within their own shop.
		with LIT:
			created = self.vendor_client.post(reverse('stores_vendor:product_create'), {
				'name': 'Rose Box', 'description': 'A dozen red roses.',
				'price': '22000.00', 'stock': '4', 'reorder_level': '1',
				'category': self.category.pk, 'size': 'medium',
				'is_sample': 'on', 'store': other.pk,
			})
		self.assertEqual(created.status_code, 302)
		rose_box = Product.objects.get(name='Rose Box')
		self.assertEqual(rose_box.store_id, self.shop.pk)
		self.assertIs(rose_box.is_sample, False)
		self.assertIs(rose_box.is_editable, True)

		# The admin can see the shop, and it is audit logged.
		self.assertIn(
			'admin_viewed_store',
			StoreStatusEvent.objects.values_list('note', flat=True),
		)

		# Suspending hides the shop from customers but not from its vendor.
		with LIT:
			suspended = self.admin_client.post(
				reverse('stores_admin:admin_store_status', args=[self.shop.slug]),
				{'action': 'suspend', 'note': 'E2E'},
			)
			vendor_still_in = self.vendor_client.get(
				reverse('stores_vendor:home')
			).status_code
		self.assertEqual(suspended.status_code, 302)
		self.shop.refresh_from_db()
		self.assertEqual(self.shop.status, StoreStatus.SUSPENDED)
		with LIT:
			self.assertEqual(
				self.customer_client.get(f'/shops/{self.shop.slug}/').status_code, 404
			)
			self.assertEqual(vendor_still_in, 200)

		# And it comes back.
		with LIT:
			self.admin_client.post(
				reverse('stores_admin:admin_store_status', args=[self.shop.slug]),
				{'action': 'reactivate'},
			)
		self.shop.refresh_from_db()
		self.assertEqual(self.shop.status, StoreStatus.ACTIVE)
		with LIT:
			self.assertEqual(
				self.customer_client.get(f'/shops/{self.shop.slug}/').status_code, 200
			)

	def _delivery(self, cart):
		from delivery.services import calculate
		quote = calculate(cart.items.all(), 'Delta', 'Warri South', '', store=self.shop)
		self.assertTrue(quote.is_available, quote.reason)
		return quote.amount or Decimal('0.00')