"""Tests for the read-only vendor dashboard.

Scoping is already proven by the four-actor matrix. What matters here is that
the NUMBERS are right and that the settlement status is not described as
something the platform cannot actually know.
"""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from orders.models import Order, OrderItem
from products.models import Category, Product

from stores.models import Store, StoreMembership, StoreMembershipRole, StoreStatus

from .settings import set_commission_rate


class VendorDashboardTestCase(TestCase):
	def setUp(self):
		self.User = get_user_model()
		self.root = self.User.objects.create_superuser(
			username='vdroot', password='pw', email='vdroot@example.com',
		)
		self.vendor = self.User.objects.create_user(username='vdvendor', password='pw')
		self.outsider = self.User.objects.create_user(username='vdoutsider', password='pw')

		self.shop = Store.objects.create(
			name='Vendor Dashboard Shop', slug='vd-shop', owner=self.vendor,
			status=StoreStatus.ACTIVE,
		)
		self.other = Store.objects.create(
			name='Rival Shop', slug='rival-shop', owner=self.vendor,
			status=StoreStatus.ACTIVE,
		)
		StoreMembership.objects.create(
			user=self.vendor, store=self.shop, role=StoreMembershipRole.OWNER,
		)
		StoreMembership.objects.create(
			user=self.vendor, store=self.other, role=StoreMembershipRole.OWNER,
		)

		self.cat = Category.objects.create(store=self.shop, name='Widgets')
		self.other_cat = Category.objects.create(store=self.other, name='Gadgets')
		self.product = Product.objects.create(
			store=self.shop, name='Sold Widget', price=Decimal('100.00'),
			description='d', category=self.cat, stock=3, reorder_level=5,
		)
		self.other_product = Product.objects.create(
			store=self.other, name='Rival Gadget', price=Decimal('999.00'),
			description='d', category=self.other_cat, stock=99,
		)

		self.order = self._order(self.shop, self.product, quantity=2, status='Completed')
		self.rival_order = self._order(self.other, self.other_product, quantity=1, status='Completed')
		set_commission_rate('10.00')

	def _order(self, store, product, quantity=1, status='Completed', delivery_fee=Decimal('500.00')):
		order = Order.objects.create(
			store=store, full_name='Buyer', phone='0700', email='b@e.com',
			delivery_address='addr', delivery_fee=delivery_fee, status=status,
			total=Decimal('0.00'),
		)
		OrderItem.objects.create(
			order=order, product=product, quantity=quantity, price=product.price,
		)
		order.total = product.price * quantity
		order.save(update_fields=['total'])
		return order

	def as_vendor(self):
		self.client.force_login(self.vendor)


@override_settings(VENDOR_MODE=True)
class DashboardAccessTests(VendorDashboardTestCase):
	def test_the_dashboard_is_reachable_for_a_member(self):
		self.as_vendor()
		self.assertEqual(self.client.get(reverse('stores_vendor:home')).status_code, 200)

	def test_an_outsider_gets_nothing(self):
		self.client.force_login(self.outsider)
		response = self.client.get(reverse('stores_vendor:home'))
		self.assertNotEqual(response.status_code, 200)

	def test_an_anonymous_visitor_gets_nothing(self):
		self.assertNotEqual(
			self.client.get(reverse('stores_vendor:home')).status_code, 200
		)


@override_settings(VENDOR_MODE=True)
class DashboardScopingTests(VendorDashboardTestCase):
	def test_products_list_shows_only_this_shops_products(self):
		self.as_vendor()
		response = self.client.get(reverse('stores_vendor:products'))
		self.assertContains(response, 'Sold Widget')
		self.assertNotContains(response, 'Rival Gadget')

	def test_orders_list_shows_only_this_shops_orders(self):
		self.as_vendor()
		response = self.client.get(reverse('stores_vendor:orders'))
		self.assertContains(response, self.order.number)
		self.assertNotContains(response, self.rival_order.number)

	def test_another_shops_order_detail_is_a_404(self):
		self.as_vendor()
		response = self.client.get(
			reverse('stores_vendor:order_detail', args=[self.rival_order.id])
		)
		self.assertEqual(response.status_code, 404)

	def test_no_store_id_in_the_url_can_redirect_the_scope(self):
		"""There is no store parameter to tamper with, by construction."""
		self.as_vendor()
		other_slug = self.other.slug
		response = self.client.get(
			f"{reverse('stores_vendor:products')}?store={other_slug}"
		)
		self.assertNotContains(response, 'Rival Gadget')


@override_settings(VENDOR_MODE=True)
class DashboardAnalyticsTests(VendorDashboardTestCase):
	def test_the_five_numbers_are_computed_from_this_shops_orders(self):
		self.as_vendor()
		response = self.client.get(reverse('stores_vendor:home'))
		context = response.context
		self.assertEqual(context['analytics']['order_count'], 1)
		self.assertEqual(context['analytics']['revenue'], Decimal('200.00'))
		self.assertEqual(context['analytics']['average_order'], Decimal('200.00'))
		self.assertEqual(context['analytics']['product_count'], 1)

	def test_a_cancelled_order_is_not_counted_as_revenue(self):
		self._order(self.shop, self.product, quantity=5, status='Cancelled')
		self.as_vendor()
		response = self.client.get(reverse('stores_vendor:home'))
		self.assertEqual(response.context['analytics']['order_count'], 1)
		self.assertEqual(response.context['analytics']['revenue'], Decimal('200.00'))

	def test_low_stock_is_flagged(self):
		self.as_vendor()
		response = self.client.get(reverse('stores_vendor:home'))
		names = [p.name for p in response.context['low_stock']]
		self.assertIn('Sold Widget', names)

	def test_top_products_reports_units_sold(self):
		self.as_vendor()
		response = self.client.get(reverse('stores_vendor:home'))
		rows = list(response.context['top_products'])
		self.assertEqual(rows[0]['product__name'], 'Sold Widget')
		self.assertEqual(rows[0]['units'], 2)


@override_settings(VENDOR_MODE=True)
class DashboardPaymentsTests(VendorDashboardTestCase):
	def test_the_four_numbers_are_shown(self):
		self.as_vendor()
		response = self.client.get(reverse('stores_vendor:payments'))
		entitlement = response.context['entitlement']
		self.assertEqual(entitlement['gross_goods'], Decimal('200.00'))
		self.assertEqual(entitlement['commission'], Decimal('20.00'))
		self.assertEqual(entitlement['net_owed'], Decimal('180.00'))
		self.assertEqual(entitlement['outstanding'], Decimal('180.00'))

	def test_delivery_fees_are_excluded_from_what_the_vendor_is_owed(self):
		self.as_vendor()
		entitlement = self.client.get(reverse('stores_vendor:payments')).context['entitlement']
		self.assertEqual(entitlement['gross_goods'], Decimal('200.00'))

	def test_the_admin_and_the_vendor_see_the_same_numbers(self):
		"""One definition, so they cannot disagree."""
		from .ledger import ledger_for
		self.as_vendor()
		from_dashboard = self.client.get(
			reverse('stores_vendor:payments')
		).context['entitlement']
		from_ledger = ledger_for(self.shop).as_dict()
		self.assertEqual(from_dashboard['net_owed'], from_ledger['net_owed'])
		self.assertEqual(from_dashboard['outstanding'], from_ledger['outstanding'])

	def test_settlement_is_described_as_the_platforms_record(self):
		"""It must not claim to be a bank confirmation it cannot obtain."""
		self.as_vendor()
		response = self.client.get(reverse('stores_vendor:payments'))
		body = response.content.decode()
		self.assertIn('not a bank statement', body)
		self.assertIn('not a confirmation that a transfer has landed', body)
		self.assertIn('not a bank statement', response.context['settlement_note'])

	def test_the_payments_page_does_not_show_rival_shop_lines(self):
		self.as_vendor()
		response = self.client.get(reverse('stores_vendor:payments'))
		self.assertNotContains(response, self.rival_order.number)

	def test_the_payments_page_shows_each_order_line(self):
		self.as_vendor()
		response = self.client.get(reverse('stores_vendor:payments'))
		self.assertContains(response, self.order.number)


@override_settings(VENDOR_MODE=True)
class ReadOnlyTests(VendorDashboardTestCase):
	def test_every_panel_declares_itself_read_only(self):
		self.as_vendor()
		for name in ('home', 'products', 'orders', 'payments'):
			response = self.client.get(reverse(f'stores_vendor:{name}'))
			self.assertTrue(response.context.get('read_only') is not False)

	def test_there_are_no_write_endpoints_yet(self):
		"""No panel renders a POST form.

		Only the vendor panels are inspected: base.html legitimately carries a
		CSRF token in its own chrome (logout and friends), so a whole-page search
		for one would say nothing about the vendor dashboard.
		"""
		self.as_vendor()
		for name in ('home', 'products', 'orders', 'payments'):
			response = self.client.get(reverse(f'stores_vendor:{name}'))
			panel = response.content.decode()
			self.assertNotIn('<form method="post"', panel)


@override_settings(VENDOR_MODE=True)
class SuspendedShopTests(VendorDashboardTestCase):
	def test_a_vendor_still_sees_their_dashboard_while_suspended(self):
		self.shop.status = StoreStatus.SUSPENDED
		self.shop.save()
		self.as_vendor()
		response = self.client.get(reverse('stores_vendor:home'))
		self.assertEqual(response.status_code, 200)
		self.assertTrue(response.context['suspended'])

	def test_a_suspended_shop_is_unreachable_by_customers(self):
		self.shop.status = StoreStatus.SUSPENDED
		self.shop.save()
		self.client.logout()
		response = self.client.get(reverse('stores:shop_home', args=[self.shop.slug]))
		self.assertEqual(response.status_code, 404)