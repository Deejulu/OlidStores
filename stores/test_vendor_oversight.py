"""The vendor's window onto the people behind the orders.

Two things live here, because they are the two halves of running a shop
unaided:

  * the customer list, and the rule that decides who is in it
  * the fulfilment chain, and the rule that decides which step comes next

Both are read from the shop's own orders. There is no cross-shop path in either.
"""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from orders.models import Order, OrderItem
from products.models import Category, Product
from stores.models import Store, StoreMembership, StoreMembershipRole, StoreStatus
from stores.utils import get_default_store


def _product(store, category, name, **extra):
	return Product.objects.create(
		store=store, name=name, price=Decimal('10.00'),
		description='d', category=category, stock=25, **extra,
	)


def _order(store, *, user=None, name='Buyer', email='', phone='', total='10.00',
		   status='Pending', product=None, quantity=1):
	order = Order.objects.create(
		store=store, user=user, full_name=name, phone=phone, email=email,
		delivery_address='1 Main Street', total=Decimal(total),
		payment_method='pay_on_delivery', status=status,
	)
	if product is not None:
		OrderItem.objects.create(
			order=order, product=product, quantity=quantity,
			price=product.price,
		)
	return order


@override_settings(VENDOR_MODE=True)
class VendorCustomerListTests(TestCase):
	"""Who a vendor may see, and what they may see about them."""

	def setUp(self):
		User = get_user_model()
		self.vendor = User.objects.create_user(username='list-vendor', password='pw')
		self.outsider = User.objects.create_user(username='list-outsider', password='pw')

		self.shop = Store.objects.create(
			name='List Shop', slug='list-shop', owner=self.vendor,
			status=StoreStatus.ACTIVE,
		)
		self.rival = Store.objects.create(
			name='Rival Shop', slug='rival-shop', owner=self.outsider,
			status=StoreStatus.ACTIVE,
		)
		StoreMembership.objects.create(
			user=self.vendor, store=self.shop, role=StoreMembershipRole.OWNER,
		)
		StoreMembership.objects.create(
			user=self.outsider, store=self.rival, role=StoreMembershipRole.OWNER,
		)

		self.category = Category.objects.create(store=self.shop, name='Gadgets')
		self.rival_category = Category.objects.create(store=self.rival, name='Gadgets')

		# Bought here, so this vendor is entitled to their details.
		self.buyer = User.objects.create_user(username='here-buyer', password='pw')
		_order(
			self.shop, user=self.buyer, name='Here Buyer',
			email='buyer@example.test', phone='0700000001', total='40.00',
		)
		# Bought only from the rival: must not appear at all, not be hidden.
		self.rival_buyer = User.objects.create_user(username='rival-buyer', password='pw')
		_order(
			self.rival, user=self.rival_buyer, name='Rival Buyer',
			email='rival-buyer@example.test', total='900.00',
		)
		# A platform account that has never bought anything.
		self.lurker = User.objects.create_user(username='lurker', password='pw')

		# A guest checkout, which has no account but did buy from this shop.
		_order(
			self.shop, name='Guest Buyer', email='guest@example.test',
			phone='0700000002', total='20.00',
		)

		self.client.force_login(self.vendor)

	def customers(self):
		response = self.client.get(reverse('stores_vendor:customers'))
		self.assertEqual(response.status_code, 200)
		return {c['email']: c for c in response.context['customers']}

	def test_a_customer_who_bought_here_appears_with_their_contact_details(self):
		customers = self.customers()
		self.assertIn('buyer@example.test', customers)
		self.assertEqual(customers['buyer@example.test']['name'], 'Here Buyer')
		self.assertEqual(customers['buyer@example.test']['phone'], '0700000001')

	def test_a_customer_who_never_bought_here_does_not_appear(self):
		"""The list is built from the shop's orders, so this is absence, not a filter."""
		customers = self.customers()
		self.assertNotIn('rival-buyer@example.test', customers)
		self.assertEqual(
			[c for c in customers.values() if c['name'] == 'Lurker'], [],
		)

	def test_a_guest_checkout_appears_because_they_bought_here(self):
		customers = self.customers()
		self.assertIn('guest@example.test', customers)
		self.assertFalse(customers['guest@example.test']['has_account'])

	def test_spend_is_this_shop_only_never_the_platform_total(self):
		"""The rule that stops a vendor profiling a customer through the platform."""
		# Same person spends heavily at the rival as well.
		_order(
			self.rival, user=self.buyer, name='Here Buyer',
			email='buyer@example.test', total='5000.00',
		)
		customers = self.customers()
		self.assertEqual(
			Decimal(customers['buyer@example.test']['spend']), Decimal('40.00'),
		)

	def test_a_customers_orders_are_counted_per_shop(self):
		_order(
			self.shop, user=self.buyer, name='Here Buyer',
			email='buyer@example.test', total='5.00',
		)
		self.assertEqual(self.customers()['buyer@example.test']['order_count'], 2)

	def test_the_order_detail_page_still_hides_the_email(self):
		"""Contact details are earned on the customer list, not spilled everywhere."""
		order = _order(
			self.shop, user=self.buyer, name='Here Buyer',
			email='private@example.test', total='9.00',
		)
		response = self.client.get(
			reverse('stores_vendor:order_detail', args=[order.pk])
		)
		self.assertEqual(response.status_code, 200)
		self.assertNotContains(response, 'private@example.test')

	def test_another_vendors_customers_are_not_reachable(self):
		"""The list is built from the membership's shop, so there is nothing to ask for."""
		self.client.force_login(self.outsider)
		customers = self.customers()
		self.assertNotIn('buyer@example.test', customers)
		self.assertIn('rival-buyer@example.test', customers)

	def test_someone_with_no_membership_is_refused(self):
		"""A 404, not a redirect: there is no shop to send them to, and a 302
		would confirm that a vendor panel exists at all."""
		self.client.force_login(self.lurker)
		response = self.client.get(reverse('stores_vendor:customers'))
		self.assertEqual(response.status_code, 404)

	def test_search_narrows_to_the_shop_customers(self):
		response = self.client.get(reverse('stores_vendor:customers'), {'q': 'guest'})
		self.assertEqual(
			[c['email'] for c in response.context['customers']],
			['guest@example.test'],
		)

	def test_the_page_explains_its_own_scope(self):
		response = self.client.get(reverse('stores_vendor:customers'))
		self.assertContains(response, 'this shop')


@override_settings(VENDOR_MODE=True)
class VendorFulfilmentTests(TestCase):
	"""Pending -> Processing -> Shipped -> Delivered, with a tracking number."""

	def setUp(self):
		User = get_user_model()
		self.vendor = User.objects.create_user(username='ship-vendor', password='pw')
		self.outsider = User.objects.create_user(username='ship-outsider', password='pw')

		self.shop = Store.objects.create(
			name='Ship Shop', slug='ship-shop', owner=self.vendor,
			status=StoreStatus.ACTIVE,
		)
		self.rival = Store.objects.create(
			name='Rival Ship Shop', slug='rival-ship-shop', owner=self.outsider,
			status=StoreStatus.ACTIVE,
		)
		StoreMembership.objects.create(
			user=self.vendor, store=self.shop, role=StoreMembershipRole.OWNER,
		)
		StoreMembership.objects.create(
			user=self.outsider, store=self.rival, role=StoreMembershipRole.OWNER,
		)
		self.category = Category.objects.create(store=self.shop, name='Gadgets')
		self.product = _product(self.shop, self.category, 'Shippable Widget')
		self.rival_category = Category.objects.create(store=self.rival, name='Gadgets')
		self.rival_product = _product(self.rival, self.rival_category, 'Rival Widget')

		self.client.force_login(self.vendor)

	def order(self, status='Pending', store=None, product=None):
		return _order(
			store or self.shop, name='Buyer', status=status,
			product=product or self.product,
		)

	def test_a_vendor_can_walk_a_pending_order_all_the_way_to_delivered(self):
		order = self.order('Pending')

		response = self.client.post(
			reverse('stores_vendor:order_process', args=[order.pk])
		)
		self.assertRedirects(
			response, reverse('stores_vendor:order_detail', args=[order.pk])
		)
		order.refresh_from_db()
		self.assertEqual(order.status, 'Processing')
		self.assertIsNone(order.shipped_at)
		self.assertIsNone(order.delivered_at)

		self.client.post(
			reverse('stores_vendor:order_ship', args=[order.pk]),
			{'tracking_number': 'TRACK-1'},
		)
		order.refresh_from_db()
		self.assertEqual(order.status, 'Shipped')
		self.assertEqual(order.tracking_number, 'TRACK-1')
		self.assertIsNotNone(order.shipped_at)
		self.assertIsNone(order.delivered_at)

		self.client.post(reverse('stores_vendor:order_deliver', args=[order.pk]))
		order.refresh_from_db()
		self.assertEqual(order.status, 'Delivered')
		self.assertIsNotNone(order.delivered_at)
		# The delivery timestamp is the moment it was delivered, not shipped.
		self.assertLessEqual(order.shipped_at, order.delivered_at)

	def test_a_vendor_cannot_skip_processing_to_reach_shipped(self):
		order = self.order('Pending')
		self.client.post(reverse('stores_vendor:order_ship', args=[order.pk]))
		order.refresh_from_db()
		self.assertEqual(order.status, 'Pending')

	def test_a_vendor_cannot_skip_shipping_to_reach_delivered(self):
		order = self.order('Processing')
		self.client.post(reverse('stores_vendor:order_deliver', args=[order.pk]))
		order.refresh_from_db()
		self.assertEqual(order.status, 'Processing')
		self.assertIsNone(order.delivered_at)

	def test_a_pending_order_cannot_be_delivered(self):
		order = self.order('Pending')
		self.client.post(reverse('stores_vendor:order_deliver', args=[order.pk]))
		order.refresh_from_db()
		self.assertEqual(order.status, 'Pending')

	def test_a_shipped_order_can_have_its_tracking_number_corrected(self):
		order = self.order('Processing')
		self.client.post(
			reverse('stores_vendor:order_ship', args=[order.pk]),
			{'tracking_number': 'MISTYPED'},
		)
		order.refresh_from_db()
		shipped_at = order.shipped_at

		self.client.post(
			reverse('stores_vendor:order_ship', args=[order.pk]),
			{'tracking_number': 'CORRECTED'},
		)
		order.refresh_from_db()
		self.assertEqual(order.status, 'Shipped')
		self.assertEqual(order.tracking_number, 'CORRECTED')
		self.assertEqual(
			order.shipped_at, shipped_at,
			'correcting a tracking number must not restamp the shipment',
		)

	def test_no_vendor_route_cancels_an_order(self):
		"""Cancelling moves money, so it stays a platform decision."""
		order = self.order('Processing')
		for route in ('order_process', 'order_ship', 'order_deliver'):
			self.client.post(reverse(f'stores_vendor:{route}', args=[order.pk]))
		order.refresh_from_db()
		self.assertEqual(order.status, 'Delivered')
		self.assertNotEqual(order.status, 'Cancelled')

	def test_another_shops_order_is_a_404_on_every_step(self):
		other = self.order('Pending', store=self.rival, product=self.rival_product)
		for route in ('order_process', 'order_ship', 'order_deliver'):
			with self.subTest(route=route):
				response = self.client.post(
					reverse(f'stores_vendor:{route}', args=[other.pk])
				)
				self.assertEqual(response.status_code, 404)
		other.refresh_from_db()
		self.assertEqual(other.status, 'Pending')

	def test_the_fulfilment_steps_are_post_only(self):
		order = self.order('Pending')
		for route in ('order_process', 'order_ship', 'order_deliver'):
			with self.subTest(route=route):
				response = self.client.get(
					reverse(f'stores_vendor:{route}', args=[order.pk])
				)
				self.assertEqual(response.status_code, 405)
		order.refresh_from_db()
		self.assertEqual(order.status, 'Pending')

	def test_a_non_member_cannot_move_any_status(self):
		order = self.order('Pending')
		self.client.force_login(self.outsider)
		response = self.client.post(
			reverse('stores_vendor:order_process', args=[order.pk])
		)
		self.assertEqual(response.status_code, 404)
		order.refresh_from_db()
		self.assertEqual(order.status, 'Pending')

	def test_the_order_page_offers_only_the_next_legal_step(self):
		pending = self.order('Pending')
		processing = self.order('Processing')
		shipped = self.order('Shipped')
		delivered = self.order('Delivered')

		page = self.client.get(
			reverse('stores_vendor:order_detail', args=[pending.pk])
		)
		self.assertTrue(page.context['can_start_processing'])
		self.assertFalse(page.context['can_ship'])
		self.assertFalse(page.context['can_deliver'])

		page = self.client.get(
			reverse('stores_vendor:order_detail', args=[processing.pk])
		)
		self.assertFalse(page.context['can_start_processing'])
		self.assertTrue(page.context['can_ship'])
		self.assertFalse(page.context['can_deliver'])

		page = self.client.get(
			reverse('stores_vendor:order_detail', args=[shipped.pk])
		)
		self.assertTrue(page.context['can_deliver'])
		self.assertTrue(page.context['can_retag'])

		page = self.client.get(
			reverse('stores_vendor:order_detail', args=[delivered.pk])
		)
		self.assertFalse(page.context['can_deliver'])
		self.assertFalse(page.context['can_ship'])

	def test_the_order_list_offers_the_next_step_for_each_status(self):
		pending = self.order('Pending')
		processing = self.order('Processing')
		shipped = self.order('Shipped')

		response = self.client.get(reverse('stores_vendor:orders'))
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, reverse('stores_vendor:order_process', args=[pending.pk]))
		self.assertContains(response, reverse('stores_vendor:order_ship', args=[processing.pk]))
		self.assertContains(response, reverse('stores_vendor:order_deliver', args=[shipped.pk]))


@override_settings(VENDOR_MODE=True)
class VendorNavigationTests(TestCase):
	"""The Vendor Dashboard link may only point at a page that exists.

	Two separate conditions, and a link needs both:

	  * a membership, so the account actually owns a shop
	  * VENDOR_MODE on, because with it off every vendor page is a 404
	    (stores/scopes.py raises VendorModeOff before it looks at anything else)

	An admin with a membership and the flag off was shown a link that 404'd.
	"""

	def setUp(self):
		User = get_user_model()
		self.vendor = User.objects.create_user(username='nav-vendor', password='pw')
		self.shop = Store.objects.create(
			name='Nav Shop', slug='nav-shop', owner=self.vendor,
			status=StoreStatus.ACTIVE,
		)
		StoreMembership.objects.create(
			user=self.vendor, store=self.shop, role=StoreMembershipRole.OWNER,
		)
		# The FIRST superuser is auto-granted ownership of the default store by
		# get_default_store(), so on a fresh database the earliest admin really
		# is a vendor of the platform shop and the link is legitimate for them.
		# Calling it here fixes that grant, so the next superuser is not given it.
		self.first_admin = User.objects.create_superuser(
			username='nav-admin-1', password='pw', email='nav1@example.test',
		)
		get_default_store()
		self.plain_admin = User.objects.create_superuser(
			username='nav-admin-2', password='pw', email='nav2@example.test',
		)
		self.category = Category.objects.create(store=self.shop, name='Gadgets')
		self.product = _product(self.shop, self.category, 'Nav Widget')

	def nav(self, user):
		self.client.force_login(user)
		body = self.client.get('/').content.decode()
		self.client.logout()
		return body

	@override_settings(VENDOR_MODE=False)
	def test_no_link_when_the_vendor_surface_is_switched_off(self):
		"""The case that was reported: a real membership, and a 404 waiting."""
		self.assertNotIn('href="/vendor/"', self.nav(self.vendor))

	@override_settings(VENDOR_MODE=True)
	def test_a_vendor_with_a_membership_gets_the_link(self):
		self.assertIn('href="/vendor/"', self.nav(self.vendor))

	@override_settings(VENDOR_MODE=True)
	def test_the_auto_granted_first_admin_gets_it_too(self):
		"""They own the default store, so /vendor/ will open for them."""
		self.assertTrue(
			StoreMembership.objects.filter(user=self.first_admin).exists()
		)
		self.assertIn('href="/vendor/"', self.nav(self.first_admin))

	@override_settings(VENDOR_MODE=True)
	def test_a_superuser_without_a_membership_gets_no_vendor_link(self):
		self.assertFalse(
			StoreMembership.objects.filter(user=self.plain_admin).exists()
		)
		body = self.nav(self.plain_admin)
		self.assertNotIn('href="/vendor/"', body)
		self.assertIn('/admin-dashboard/', body)


@override_settings(VENDOR_MODE=True)
class TemplateCommentTests(TestCase):
	"""No template syntax may reach the page.

	Multi-line `{# ... #}` is not a comment in Django - the tag regex does not
	match across newlines, so the text falls through as literal output. Ten
	explanations in these templates were visible on the page until this caught
	it, so the check is now part of the suite.
	"""

	def assertNoTemplateSyntax(self, response):
		body = response.content.decode('utf-8', 'replace')
		self.assertNotIn('{#', body, 'a template comment was rendered as text')
		self.assertNotIn('#}', body, 'a template comment was rendered as text')
		self.assertNotIn('{%', body, 'a template tag was rendered as text')
		return response

	def setUp(self):
		User = get_user_model()
		self.vendor = User.objects.create_user(username='cmt-vendor', password='pw')
		self.customer = User.objects.create_user(username='cmt-customer', password='pw')
		self.shop = Store.objects.create(
			name='Comment Shop', slug='comment-shop', owner=self.vendor,
			status=StoreStatus.ACTIVE,
		)
		StoreMembership.objects.create(
			user=self.vendor, store=self.shop, role=StoreMembershipRole.OWNER,
		)
		self.category = Category.objects.create(store=self.shop, name='Gadgets')
		self.product = _product(self.shop, self.category, 'Comment Widget')
		self.order = _order(
			self.shop, user=self.customer, name='Buyer',
			email='cmt-buyer@example.test', status='Pending', product=self.product,
		)

	def test_the_vendor_pages_render_clean(self):
		self.client.force_login(self.vendor)
		for name in ('home', 'orders', 'customers', 'activity'):
			with self.subTest(page=name):
				response = self.client.get(reverse(f'stores_vendor:{name}'))
				self.assertEqual(response.status_code, 200)
				self.assertNoTemplateSyntax(response)
		self.assertNoTemplateSyntax(
			self.client.get(reverse('stores_vendor:order_detail', args=[self.order.pk]))
		)

	def test_the_customer_order_history_renders_clean(self):
		self.client.force_login(self.customer)
		for route in ('users:order_history', 'orders:order_history'):
			with self.subTest(page=route):
				response = self.client.get(reverse(route))
				self.assertEqual(response.status_code, 200)
				self.assertNoTemplateSyntax(response)
