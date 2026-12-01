"""The super admin's two halves, and the nav that makes them findable.

A super admin here is two people in one login: the owner of one shop (David owns
the platform's own shop) and the operator of every shop on the platform. Those
are the same vendor dashboard pointed at different rows, so they are two panels
and two sections rather than a new dashboard.

The nav test at the bottom is the one that matters most. David found the
missing oversight by looking at the site, not by reading a test, and nothing in
the suite asserted the link was discoverable. That is the gap.
"""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from orders.models import Order, OrderItem
from products.models import Category, Product
from stores.models import Store, StoreMembership, StoreMembershipRole, StoreStatus
from stores.utils import get_default_store

REFUSED = (302, 404)


def _product(store, category, name, **extra):
	return Product.objects.create(
		store=store, name=name, price=Decimal('10.00'),
		description='d', category=category, stock=10, **extra,
	)


@override_settings(VENDOR_MODE=True)
class PlatformOverviewActorTests(TestCase):
	"""One test per actor. Refused means 302 or 404, never 200."""

	def setUp(self):
		User = get_user_model()
		# The first superuser is auto-granted the default store by
		# get_default_store(), which is exactly David's position.
		self.admin_vendor = User.objects.create_superuser(
			username='ov-admin-vendor', password='pw', email='ov1@example.test',
		)
		self.own_shop = get_default_store()

		# A superuser with no membership: an operator, not a shop owner.
		self.plain_admin = User.objects.create_superuser(
			username='ov-admin-plain', password='pw', email='ov2@example.test',
		)

		self.vendor = User.objects.create_user(username='ov-vendor', password='pw')
		self.rival_shop = Store.objects.create(
			name='Rival Shop', slug='ov-rival', owner=self.vendor,
			status=StoreStatus.ACTIVE,
		)
		StoreMembership.objects.create(
			user=self.vendor, store=self.rival_shop,
			role=StoreMembershipRole.OWNER,
		)
		self.customer = User.objects.create_user(username='ov-customer', password='pw')

		self.url = reverse('stores_admin:admin_overview')

	def test_the_shop_owning_admin_gets_both_halves(self):
		self.client.force_login(self.admin_vendor)
		response = self.client.get(self.url)
		self.assertEqual(response.status_code, 200)
		self.assertEqual(
			response.context['own']['store'].pk, self.own_shop.pk,
			'the own-business panel must resolve from this account membership',
		)
		self.assertEqual(response.context['own_shop_label'], self.own_shop.name)
		self.assertContains(response, 'Your own business')
		self.assertContains(response, 'Vendors you oversee')

	def test_an_admin_without_a_shop_is_told_so_rather_than_shown_zeros(self):
		self.assertFalse(
			StoreMembership.objects.filter(user=self.plain_admin).exists()
		)
		self.client.force_login(self.plain_admin)
		response = self.client.get(self.url)
		self.assertEqual(response.status_code, 200)
		self.assertIsNone(response.context['own'])
		self.assertContains(response, 'no shop of your own')

	def test_a_vendor_is_refused(self):
		self.client.force_login(self.vendor)
		self.assertIn(self.client.get(self.url).status_code, REFUSED)

	def test_a_customer_is_refused(self):
		self.client.force_login(self.customer)
		self.assertIn(self.client.get(self.url).status_code, REFUSED)

	def test_anonymous_is_refused(self):
		self.assertIn(self.client.get(self.url).status_code, REFUSED)

	def test_the_vendor_panel_never_leaks_another_shops_numbers(self):
		"""The oversight panel is cross-store by design; the own panel is not."""
		from stores.settings import set_commission_rate

		set_commission_rate('10.00')
		category = Category.objects.create(store=self.rival_shop, name='Rival')
		product = _product(self.rival_shop, category, 'Rival Widget')
		order = Order.objects.create(
			store=self.rival_shop, full_name='Buyer', phone='0700000000',
			delivery_address='Elsewhere', total=Decimal('500.00'), status='Delivered',
		)
		OrderItem.objects.create(
			order=order, product=product, quantity=1, price=product.price,
		)

		self.client.force_login(self.admin_vendor)
		response = self.client.get(self.url)
		self.assertEqual(response.status_code, 200)
		# Rival revenue belongs in the oversight panel, never in "your own".
		self.assertEqual(response.context['own']['revenue'], Decimal('0.00'))
		self.assertEqual(
			response.context['own']['order_count'], 0,
			'another shop\'s orders must not appear in my own business panel',
		)
		self.assertEqual(
			response.context['commission_all'], Decimal('1.00'),
			'commission is per order then summed, and gross is the goods value '
			'(item prices), not the order total: 10.00 of goods at 10%',
		)


@override_settings(VENDOR_MODE=False)
class PlatformOverviewWithFlagOffTests(TestCase):
	"""Dark by default: with the flag off the surface does not exist."""

	def test_the_overview_is_not_served(self):
		User = get_user_model()
		admin = User.objects.create_superuser(
			username='ov-dark-admin', password='pw', email='ov3@example.test',
		)
		self.client.force_login(admin)
		self.assertIn(
			self.client.get(reverse('stores_admin:admin_overview')).status_code,
			REFUSED,
		)


@override_settings(VENDOR_MODE=True)
class VendorHomeActorTests(TestCase):
	"""The vendor landing page, per actor.

	The one place a superuser with no membership is NOT refused: they get the
	empty state, because five zeros read as a broken query rather than as
	"there is no shop here".
	"""

	def setUp(self):
		User = get_user_model()
		self.admin_vendor = User.objects.create_superuser(
			username='vh-admin-vendor', password='pw', email='vh1@example.test',
		)
		get_default_store()
		self.plain_admin = User.objects.create_superuser(
			username='vh-admin-plain', password='pw', email='vh2@example.test',
		)
		self.vendor = User.objects.create_user(username='vh-vendor', password='pw')
		self.shop = Store.objects.create(
			name='VH Shop', slug='vh-shop', owner=self.vendor,
			status=StoreStatus.ACTIVE,
		)
		StoreMembership.objects.create(
			user=self.vendor, store=self.shop, role=StoreMembershipRole.OWNER,
		)
		self.customer = User.objects.create_user(username='vh-customer', password='pw')
		self.url = reverse('stores_vendor:home')

	def test_a_vendor_sees_their_own_dashboard(self):
		self.client.force_login(self.vendor)
		response = self.client.get(self.url)
		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.context['store'].pk, self.shop.pk)
		self.assertContains(response, self.shop.name)

	def test_the_shop_owning_admin_sees_their_own_dashboard(self):
		self.client.force_login(self.admin_vendor)
		response = self.client.get(self.url)
		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.context['store'].pk, get_default_store().pk)

	def test_an_admin_without_a_shop_gets_the_explained_empty_state(self):
		self.client.force_login(self.plain_admin)
		response = self.client.get(self.url)
		self.assertEqual(response.status_code, 200)
		self.assertNotIn('store', response.context)
		self.assertContains(response, 'no shop of your own')
		# The empty state must point at the screens this account CAN use.
		self.assertContains(response, reverse('stores_admin:admin_overview'))

	def test_a_customer_still_gets_a_404(self):
		"""The empty state is for superusers. A customer is not an operator."""
		self.client.force_login(self.customer)
		self.assertEqual(self.client.get(self.url).status_code, 404)

	def test_anonymous_is_redirected_to_login(self):
		response = self.client.get(self.url)
		self.assertIn(response.status_code, REFUSED)

	def test_the_empty_state_does_not_apply_to_the_other_vendor_pages(self):
		"""One lenient page, not a loosened scope.

		An account with no membership reaching the orders or customers list would
		be a scoping failure, so those still 404.
		"""
		self.client.force_login(self.plain_admin)
		for name in ('orders', 'customers', 'activity'):
			with self.subTest(page=name):
				self.assertEqual(
					self.client.get(reverse(f'stores_vendor:{name}')).status_code, 404
				)


@override_settings(VENDOR_MODE=True)
class NavDiscoverabilityTests(TestCase):
	"""The gap that let this slip: nothing asserted the link was findable.

	David is not a test reader. These assert the thing a person would do - look
	for the vendor oversight in the nav - on both navs, because he spends his
	time on the public site, not inside the dashboard.
	"""

	def setUp(self):
		User = get_user_model()
		self.admin_vendor = User.objects.create_superuser(
			username='nav-admin-vendor', password='pw', email='nav1@example.test',
		)
		get_default_store()
		self.plain_admin = User.objects.create_superuser(
			username='nav-admin-plain', password='pw', email='nav2@example.test',
		)
		self.vendor = User.objects.create_user(username='nav-vendor', password='pw')
		self.shop = Store.objects.create(
			name='Nav Shop', slug='nav-shop', owner=self.vendor,
			status=StoreStatus.ACTIVE,
		)
		StoreMembership.objects.create(
			user=self.vendor, store=self.shop, role=StoreMembershipRole.OWNER,
		)
		self.customer = User.objects.create_user(username='nav-customer', password='pw')

		self.overview_url = reverse('stores_admin:admin_overview')
		self.vendors_url = reverse('stores_admin:admin_business_owners')

	def nav(self, user, path='/'):
		"""The NAV BAR only, not the whole page.

		The footer legitimately links the gallery, about and contact pages, so a
		whole-page assertion about the nav would be asserting nothing. This cuts
		out the <nav> block so "is the bar thin" is answered about the bar.
		"""
		self.client.force_login(user)
		body = self.client.get(path).content.decode()
		self.client.logout()
		start = body.find('<nav')
		end = body.find('</nav>', start)
		self.assertNotEqual(start, -1, 'no nav block in the page')
		return body[start:end]

	def test_a_superadmin_finds_the_oversight_from_the_public_nav(self):
		body = self.nav(self.admin_vendor)
		self.assertIn(self.overview_url, body)
		self.assertIn(self.vendors_url, body)

	def test_a_superadmin_finds_it_from_the_admin_nav_too(self):
		body = self.nav(self.admin_vendor, reverse('admin_dashboard:dashboard_home'))
		self.assertIn(self.overview_url, body)
		self.assertIn(self.vendors_url, body)

	def test_the_oversight_is_labelled_not_just_present(self):
		"""A link with no label is the thing that was not found."""
		body = self.nav(self.admin_vendor)
		self.assertIn('Platform overview', body)
		self.assertIn('All vendors', body)

	def test_a_vendor_does_not_see_the_platform_oversight(self):
		body = self.nav(self.vendor)
		self.assertNotIn(self.overview_url, body)
		self.assertNotIn(self.vendors_url, body)
		self.assertIn('href="/vendor/"', body, 'a vendor still gets their own shop')

	def test_a_customer_sees_neither(self):
		body = self.nav(self.customer)
		self.assertNotIn(self.overview_url, body)
		self.assertNotIn(self.vendors_url, body)
		self.assertNotIn('href="/vendor/"', body)

	def test_the_dashboard_holds_what_left_the_nav(self):
		"""Nothing was deleted; it moved onto one of the two halves."""
		self.client.force_login(self.admin_vendor)

		chooser = self.client.get(
			reverse('admin_dashboard:dashboard_home')
		).content.decode()
		self.assertIn(reverse('admin_dashboard:management_center'), chooser)
		self.assertIn(reverse('admin_dashboard:personal_shop'), chooser)

		management = self.client.get(
			reverse('admin_dashboard:management_center')
		).content.decode()
		for moved in (
			self.overview_url, self.vendors_url,
			reverse('stores_platform:directory'), reverse('stores_platform:catalog'),
			reverse('admin_dashboard:content_manage'),
			reverse('admin_dashboard:inventory_management'),
		):
			with self.subTest(management_center=moved):
				self.assertIn(moved, management)

	def test_the_superuser_nav_is_thin(self):
		"""Five links, no section headings.

		The headings ("your business" / "platform") were tried and cut: with five
		items they took more room than they explained. And only ONE dashboard -
		the bar already had a Dashboard going to the control centre with
		products, orders and customers on it, and a second link reading "Vendor
		dashboard" told the reader nothing about which of the two they were being
		sent to.
		"""
		body = self.nav(self.admin_vendor)
		self.assertNotIn(reverse('stores_platform:catalog'), body)
		self.assertNotIn('href="/gallery/"', body)
		self.assertNotIn('href="/about/"', body)
		self.assertNotIn('href="/contact/"', body)
		self.assertNotIn('href="/vendor/"', body)
		self.assertNotIn('Your business</li>', body)
		self.assertNotIn('Platform</li>', body)
		self.assertNotIn('nav-section-label', body)
		# Count anchors, not the nav-link class: the dark-mode toggle is a
		# <button> that also carries nav-link.
		self.assertEqual(
			body.count('<a href='), 5,
			'Home, My shop, Dashboard, Platform overview, All vendors',
		)

	def test_a_customers_public_nav_is_untouched(self):
		"""The reduction is superuser-only. Customers keep browsing the site."""
		body = self.nav(self.customer)
		for link in ('/shop/', '/gallery/', '/about/', '/contact/'):
			with self.subTest(link=link):
				self.assertIn(f'href="{link}"', body)

	def test_a_vendors_public_nav_keeps_the_shop_browsing_links(self):
		body = self.nav(self.vendor)
		for link in ('/shop/', '/gallery/', '/about/', '/contact/'):
			with self.subTest(link=link):
				self.assertIn(f'href="{link}"', body)


@override_settings(VENDOR_MODE=True)
class DashboardHalfTests(TestCase):
	"""The two halves, per actor. One test per screen per actor."""

	def setUp(self):
		User = get_user_model()
		self.admin_vendor = User.objects.create_superuser(
			username='dh-admin-vendor', password='pw', email='dh1@example.test',
		)
		self.own_shop = get_default_store()
		self.plain_admin = User.objects.create_superuser(
			username='dh-admin-plain', password='pw', email='dh2@example.test',
		)
		self.vendor = User.objects.create_user(username='dh-vendor', password='pw')
		self.shop = Store.objects.create(
			name='DH Shop', slug='dh-shop', owner=self.vendor,
			status=StoreStatus.ACTIVE,
		)
		StoreMembership.objects.create(
			user=self.vendor, store=self.shop, role=StoreMembershipRole.OWNER,
		)
		self.rival_shop = self.shop
		self.overview_url = reverse('stores_admin:admin_overview')
		self.vendors_url = reverse('stores_admin:admin_business_owners')
		self.customer = User.objects.create_user(username='dh-customer', password='pw')

	def test_the_dashboard_is_a_chooser_and_not_a_list_of_tools(self):
		"""Two ways out, and no tool cards of its own.

		The reason this page existed in the old shape was that one page had to
		hold both halves at once. It no longer holds either.
		"""
		self.client.force_login(self.admin_vendor)
		body = self.client.get(
			reverse('admin_dashboard:dashboard_home')
		).content.decode()
		self.assertIn('Admin Management Center', body)
		self.assertIn('Admin Personal Shop', body)
		for tool in ('/admin-dashboard/products/', '/admin-dashboard/orders/',
					 '/admin-dashboard/content/'):
			with self.subTest(tool=tool):
				self.assertNotIn(tool, body)

	def test_the_management_center_holds_only_platform_level_items(self):
			"""Platform oversight only, per the brief.

			Anything about one shop's day-to-day belongs to the Personal Shop side.
			A shop-operational card leaking in here is the exact muddle this split
			was built to end, so it is asserted rather than assumed.

			Note: this page's card list is maintained elsewhere and has been
			reshaped since this test was written; it asserts the rule, not the
			full inventory of cards.
			"""
			self.client.force_login(self.admin_vendor)
			body = self.client.get(
				reverse('admin_dashboard:management_center')
			).content.decode()

			for platform in (
				self.overview_url, self.vendors_url,
				reverse('stores_admin:admin_activity'),
				reverse('stores_admin:admin_commission'),
				reverse('admin_dashboard:content_manage'),
				reverse('admin_dashboard:inventory_management'),
			):
				with self.subTest(platform_item=platform):
					self.assertIn(platform, body)

			for shop_operational in (
				'/admin-dashboard/products/', '/admin-dashboard/categories/',
				'/admin-dashboard/orders/', '/admin-dashboard/customers/',
				'/vendor/orders/', '/vendor/customers/', '/vendor/payments/',
			):
				with self.subTest(shop_operational=shop_operational):
					self.assertNotIn(shop_operational, body)

	def test_the_control_center_name_is_gone_from_the_ui(self):
		"""Full rename, not just the landing page."""
		self.client.force_login(self.admin_vendor)
		for path in (
			reverse('admin_dashboard:dashboard_home'),
			reverse('admin_dashboard:management_center'),
			reverse('admin_dashboard:personal_shop'),
		):
			with self.subTest(path=path):
				body = self.client.get(path).content.decode()
				self.assertNotIn('Control Center', body)
				self.assertIn('Management Center', body)

	def test_the_personal_shop_offers_the_eight_shop_tools(self):
		"""Products through feedback, whatever route each one takes.

		This page is maintained elsewhere and currently points the shop tools at
		the admin screens rather than the vendor ones. Either is a valid answer;
		what is asserted here is that all eight tools are offered, so the page
		cannot quietly lose one.
		"""
		self.client.force_login(self.admin_vendor)
		body = self.client.get(
			reverse('admin_dashboard:personal_shop')
		).content.decode()

		for tool in (
			'/admin-dashboard/products/', '/admin-dashboard/categories/',
			'/admin-dashboard/orders/',
			reverse('admin_dashboard:payments_dashboard'),
			'/admin-dashboard/customers/', '/admin-dashboard/analytics/',
			'/admin-dashboard/chat/', '/admin-dashboard/feedback/',
		):
			with self.subTest(tool=tool):
				self.assertIn(tool, body)

		# And the vendor-native entries, which are the same code path every
		# other vendor gets rather than a parallel copy for the admin.
		self.assertIn(reverse('stores_vendor:home'), body)
		self.assertIn(reverse('stores_vendor:content'), body)

	def test_the_personal_shop_resolves_the_shop_from_membership(self):
		self.assertEqual(
			self.client.get(
				reverse('admin_dashboard:personal_shop')
			).context['own_store'].pk, self.own_shop.pk,
			'the shop comes from this account membership, never a URL parameter',
		)

	def test_the_vendor_panel_shows_only_the_admins_own_shop(self):
		"""Same views, same scoping - proven by the data, not the URL."""
		rival_category = Category.objects.create(store=self.rival_shop, name='Rival')
		mine_category = Category.objects.create(store=self.own_shop, name='Mine')
		_product(self.rival_shop, rival_category, 'Rival Widget')
		_product(self.own_shop, mine_category, 'Own Widget')

		self.client.force_login(self.admin_vendor)
		body = self.client.get(reverse('stores_vendor:products')).content.decode()
		self.assertIn('Own Widget', body)
		self.assertNotIn('Rival Widget', body)

	def test_the_personal_shop_says_which_shop_it_is(self):
		"""The heading names the shop, so a platform-wide screen behind it is
		at least never mistaken for this shop's numbers."""
		self.client.force_login(self.admin_vendor)
		response = self.client.get(reverse('admin_dashboard:personal_shop'))
		self.assertContains(response, self.own_shop.name)

	def test_each_half_links_to_the_other(self):
		self.client.force_login(self.admin_vendor)
		for page, other in (
			('management_center', 'personal_shop'),
			('personal_shop', 'management_center'),
		):
			with self.subTest(page=page):
				body = self.client.get(
					reverse(f'admin_dashboard:{page}')
				).content.decode()
				self.assertIn(reverse(f'admin_dashboard:{other}'), body)

	def test_an_admin_with_no_shop_is_explained_not_shown_dead_links(self):
		self.client.force_login(self.plain_admin)
		body = self.client.get(
			reverse('admin_dashboard:personal_shop')
		).content.decode()
		self.assertIn('No shop of your own yet', body)
		self.assertNotIn(reverse('stores_vendor:products'), body)

	def test_a_vendor_is_refused_both_halves(self):
		self.client.force_login(self.vendor)
		for page in ('dashboard_home', 'management_center', 'personal_shop'):
			with self.subTest(page=page):
				self.assertIn(
					self.client.get(reverse(f'admin_dashboard:{page}')).status_code,
					REFUSED,
				)

	def test_a_customer_is_refused_both_halves(self):
		self.client.force_login(self.customer)
		for page in ('dashboard_home', 'management_center', 'personal_shop'):
			with self.subTest(page=page):
				self.assertIn(
					self.client.get(reverse(f'admin_dashboard:{page}')).status_code,
					REFUSED,
				)

	def test_anonymous_is_refused_both_halves(self):
		for page in ('dashboard_home', 'management_center', 'personal_shop'):
			with self.subTest(page=page):
				self.assertIn(
					self.client.get(reverse(f'admin_dashboard:{page}')).status_code,
					REFUSED,
				)


@override_settings(VENDOR_MODE=True)
class MergedVendorPageTests(TestCase):
	"""Platform Overview and All Vendors are one page now.

	They were two screens, and choosing between them to see either was the same
	problem as two dashboard links in the nav. The numbers sit above the list.
	"""

	def setUp(self):
		User = get_user_model()
		self.admin_vendor = User.objects.create_superuser(
			username='mv-admin', password='pw', email='mv@example.test',
		)
		self.own_shop = get_default_store()
		self.rival_owner = User.objects.create_user(
			username='mv-vendor', password='pw',
		)
		self.rival = Store.objects.create(
			name='MV Rival', slug='mv-rival', owner=self.rival_owner,
			status=StoreStatus.ACTIVE,
		)
		self.customer = User.objects.create_user(username='mv-customer', password='pw')
		self.url = reverse('stores_admin:admin_business_owners')

	def test_one_page_carries_both_the_numbers_and_the_list(self):
		self.client.force_login(self.admin_vendor)
		body = self.client.get(self.url).content.decode()
		# The list, every shop the same way
		self.assertIn(self.own_shop.name, body)
		self.assertIn(self.rival.name, body)
		self.assertIn('Products', body)
		self.assertIn('Revenue', body)
		# And the summary, on the same page
		self.assertIn('All shops', body)
		self.assertIn('Awaiting approval', body)
		self.assertIn('Commission this month', body)

	def test_the_operators_own_shop_is_just_another_row(self):
		"""No special panel for it here.

		It used to get a "Your own business" block above the list, which meant
		the admin read their own numbers from a different place than everyone
		 else's and could not compare like with like. It is a row and a
		drill-down like the rest; its own numbers belong to the Personal Shop.
		"""
		self.client.force_login(self.admin_vendor)
		body = self.client.get(self.url).content.decode()
		self.assertNotIn('Your own business', body)
		self.assertNotIn('Your net owed', body)
		self.assertNotIn('own_shop_label', body)
		self.assertNotIn('own', self.client.get(self.url).context)

		# And it is reachable through the same button as every other shop.
		self.assertIn(
			reverse('stores_admin:admin_store', args=[self.own_shop.slug]), body,
		)

	def test_the_own_shop_drilldown_works_like_the_others(self):
		self.client.force_login(self.admin_vendor)
		for shop in (self.own_shop, self.rival):
			with self.subTest(shop=shop.name):
				response = self.client.get(
					reverse('stores_admin:admin_store', args=[shop.slug])
				)
				self.assertEqual(response.status_code, 200)
				self.assertContains(response, shop.name)
				self.assertContains(response, 'Gross goods')

	def test_the_summary_numbers_are_in_the_context(self):
		self.client.force_login(self.admin_vendor)
		ctx = self.client.get(self.url).context
		self.assertEqual(ctx['vendor_count'], 2)
		self.assertEqual(ctx['live_count'], 2)
		self.assertIn('commission_period', ctx)
		self.assertIn('commission_all', ctx)

	def test_the_status_tiles_filter_the_list_below_them(self):
		self.client.force_login(self.admin_vendor)
		self.rival.status = StoreStatus.SUSPENDED
		self.rival.save(update_fields=['status'])

		body = self.client.get(self.url).content.decode()
		self.assertIn('href="?status=suspended"', body)
		self.assertIn('href="?status=submitted"', body)
		self.assertIn('href="?status=active"', body)

		filtered = self.client.get(self.url, {'status': 'suspended'})
		self.assertEqual(
			[r['store'].name for r in filtered.context['rows']], [self.rival.name],
		)

	def test_the_old_overview_url_lands_on_the_merged_page(self):
		"""A bookmark from before the merge must not 404."""
		self.client.force_login(self.admin_vendor)
		response = self.client.get(reverse('stores_admin:admin_overview'))
		self.assertRedirects(response, self.url)

	def test_an_admin_with_no_shop_still_gets_the_whole_platform_list(self):
		"""Nothing on this page depends on owning a shop."""
		plain = get_user_model().objects.create_superuser(
			username='mv-plain', password='pw', email='mv2@example.test',
		)
		self.client.force_login(plain)
		response = self.client.get(self.url)
		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.context['vendor_count'], 2)
		self.assertEqual(len(response.context['rows']), 2)

	def test_the_nav_and_the_management_center_show_one_vendors_link(self):
		self.client.force_login(self.admin_vendor)
		for path in ('/', reverse('admin_dashboard:management_center')):
			with self.subTest(path=path):
				body = self.client.get(path).content.decode()
				self.assertIn(reverse('stores_admin:admin_business_owners'), body)
				# Asserted as a LINK, not as a bare string: the old /platform/admin/
				# path still appears in the page as a redirect target, so matching the
				# raw string would fail on that rather than on a real second link.
				self.assertNotIn(
					'href="' + reverse('stores_admin:admin_overview') + '"', body,
					'the merged page must not still be linked under its old name',
				)

	def test_a_vendor_is_refused(self):
		self.client.force_login(self.rival_owner)
		self.assertIn(self.client.get(self.url).status_code, REFUSED)

	def test_a_customer_is_refused(self):
		self.client.force_login(self.customer)
		self.assertIn(self.client.get(self.url).status_code, REFUSED)

	def test_anonymous_is_refused(self):
		self.assertIn(self.client.get(self.url).status_code, REFUSED)


@override_settings(VENDOR_MODE=True)
class InventoryManagementTests(TestCase):
	"""Cross-store inventory, VIEW ONLY.

	The decision was view-only: a superadmin does not edit a vendor's catalogue
	from here, because a change to a vendor's products must stay attributable to
	that vendor. Enforced by the absence of any write route, which is asserted
	below - not by a disabled button.
	"""

	def setUp(self):
		User = get_user_model()
		self.admin = User.objects.create_superuser(
			username='inv-admin', password='pw', email='inv@example.test',
		)
		self.rival_owner = User.objects.create_user(
			username='inv-vendor', password='pw',
		)
		self.shop_a = get_default_store()
		self.shop_b = Store.objects.create(
			name='Inv Shop B', slug='inv-shop-b', owner=self.rival_owner,
			status=StoreStatus.ACTIVE,
		)
		cat_a = Category.objects.create(store=self.shop_a, name='Inv Cat A')
		cat_b = Category.objects.create(store=self.shop_b, name='Inv Cat B')
		self.product_a = _product(self.shop_a, cat_a, 'Inventory A Widget')
		self.product_b = _product(self.shop_b, cat_b, 'Inventory B Widget')

		self.url = reverse('admin_dashboard:inventory_management')

	def test_it_shows_products_from_every_shop_labelled_by_shop(self):
		self.client.force_login(self.admin)
		response = self.client.get(self.url)
		self.assertEqual(response.status_code, 200)
		body = response.content.decode()
		self.assertIn('Inventory A Widget', body)
		self.assertIn('Inventory B Widget', body)
		# Each row names the shop it belongs to, so a row is never ambiguous.
		self.assertIn(self.shop_a.name, body)
		self.assertIn(self.shop_b.name, body)
		self.assertEqual(
			{p.store_id for p in response.context['products']},
			{self.shop_a.pk, self.shop_b.pk},
		)

	def test_it_shows_categories_from_every_shop(self):
		self.client.force_login(self.admin)
		response = self.client.get(self.url)
		self.assertEqual(
			{c.store_id for c in response.context['categories']},
			{self.shop_a.pk, self.shop_b.pk},
		)

	def test_the_shop_filter_narrows_the_inventory(self):
		self.client.force_login(self.admin)
		response = self.client.get(self.url, {'shop': self.shop_b.slug})
		self.assertEqual(
			[p.name for p in response.context['products']], ['Inventory B Widget'],
		)
		self.assertNotContains(response, 'Inventory A Widget')

	def test_search_narrows_the_inventory(self):
		self.client.force_login(self.admin)
		response = self.client.get(self.url, {'q': 'B Widget'})
		self.assertEqual(
			[p.name for p in response.context['products']], ['Inventory B Widget'],
		)

	def test_an_unknown_shop_is_a_404_not_a_silent_widening(self):
		self.client.force_login(self.admin)
		self.assertEqual(
			self.client.get(self.url, {'shop': 'no-such-shop'}).status_code, 404,
		)

	def test_view_only_is_enforced_not_merely_hidden(self):
		"""No write endpoint exists on this surface, from any verb."""
		self.client.force_login(self.admin)
		body = self.client.get(self.url).content.decode()
		for marker in ('bulk_action', 'product_ids', 'name="price"', 'name="stock"'):
			with self.subTest(marker=marker):
				self.assertNotIn(marker, body)

		for method in (self.client.post, self.client.put):
			response = method(self.url, {
				'product_ids': [str(self.product_b.pk)], 'bulk_action': 'delete',
			})
			# 405 from the view, which is GET only. The refusal is the decorator,
			# not a missing button: a payload posted here reaches nothing.
			self.assertEqual(response.status_code, 405)
		self.product_b.refresh_from_db()
		self.assertEqual(
			self.product_b.price, Decimal('10.00'),
			'nothing on the inventory surface may change a vendor product',
		)
		self.assertTrue(
			Product.objects.filter(pk=self.product_b.pk).exists(),
			'nothing on the inventory surface may delete a vendor product',
		)

	def test_the_page_says_it_is_view_only(self):
		self.client.force_login(self.admin)
		self.assertContains(self.client.get(self.url), 'View only')

	def test_a_vendor_is_refused(self):
		self.client.force_login(self.rival_owner)
		self.assertIn(self.client.get(self.url).status_code, REFUSED)

	def test_a_customer_is_refused(self):
		customer = get_user_model().objects.create_user(
			username='inv-customer', password='pw',
		)
		self.client.force_login(customer)
		self.assertIn(self.client.get(self.url).status_code, REFUSED)

	def test_anonymous_is_refused(self):
		self.assertIn(self.client.get(self.url).status_code, REFUSED)

	def test_it_is_reachable_from_the_management_center(self):
		self.client.force_login(self.admin)
		body = self.client.get(
			reverse('admin_dashboard:management_center')
		).content.decode()
		self.assertIn(reverse('admin_dashboard:inventory_management'), body)


@override_settings(VENDOR_MODE=True)
class VendorContentScopeTests(TestCase):
	"""A vendor writes two things: their shop's name, and how to reach it."""

	def setUp(self):
		User = get_user_model()
		self.vendor = User.objects.create_user(username='vc-vendor', password='pw')
		self.shop = Store.objects.create(
			name='VC Shop', slug='vc-shop', owner=self.vendor,
			status=StoreStatus.ACTIVE,
		)
		StoreMembership.objects.create(
			user=self.vendor, store=self.shop, role=StoreMembershipRole.OWNER,
		)
		self.customer = User.objects.create_user(username='vc-customer', password='pw')
		self.url = reverse('stores_vendor:content')

	def test_the_form_offers_only_the_name_and_contact_details(self):
		self.client.force_login(self.vendor)
		body = self.client.get(self.url).content.decode()
		for field in ('name', 'contact_email', 'contact_phone', 'social_links'):
			with self.subTest(field=field):
				self.assertIn(f'name="{field}"', body)
		for field in ('tagline', 'about', 'return_policy'):
			with self.subTest(field=field):
				self.assertNotIn(f'name="{field}"', body)

	def test_a_crafted_post_cannot_write_platform_content(self):
		self.client.force_login(self.vendor)
		self.client.post(self.url, {
			'name': 'Still Fine',
			'return_policy': '90 days, no questions.',
		})
		self.shop.refresh_from_db()
		self.assertEqual(self.shop.return_policy, '')
		self.assertEqual(
			self.shop.name, 'VC Shop',
			'a refused submission must not partially apply',
		)

	def test_a_vendor_cannot_edit_another_shops_content(self):
		other = Store.objects.create(
			name='VC Other', slug='vc-other', owner=self.vendor,
			status=StoreStatus.ACTIVE,
		)
		self.client.force_login(self.vendor)
		response = self.client.post(
			reverse('stores_vendor:content') + f'?store_id={other.pk}',
			{'name': 'Hijacked'},
		)
		self.assertIn(response.status_code, REFUSED)
		other.refresh_from_db()
		self.assertEqual(other.name, 'VC Other')

	def test_a_customer_is_refused(self):
		self.client.force_login(self.customer)
		self.assertIn(self.client.get(self.url).status_code, REFUSED)

	def test_anonymous_is_refused(self):
		self.assertIn(self.client.get(self.url).status_code, REFUSED)
