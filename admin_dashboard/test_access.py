"""The legacy admin dashboard's access gate.

`admin_role_required` used to accept `role == 'admin'` as an alternative to
`is_superuser`. Every account that holds role='admin' is already a superuser and
no customer-facing form writes that field, so this did not expose the dashboard
to anyone who could not already reach it: the finding was LATENT, not a live
breach.

These tests are here to keep it that way. The one that matters is
`test_role_admin_without_superuser_is_refused`: it builds the account the old
check would have admitted, and asserts it is refused. The other pages are
covered because the decorator is the only gate every one of them shares.
"""

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

# A spread across the dashboard, not just the home page: one decorator, many
# pages, and the destructive ones are the reason the gate matters.
DASHBOARD_PAGES = (
	'dashboard_home',
	'product_list',
	'order_list',
	'customer_list',
	'feedback_list',
)


class AdminDashboardAccessTests(TestCase):

	def setUp(self):
		User = get_user_model()
		self.superuser = User.objects.create_superuser(
			username='gatekeeper', password='pw', email='gate@example.com',
		)
		self.superuser.role = 'admin'
		self.superuser.is_staff = True
		self.superuser.save()

		# The account the old `role == 'admin'` branch would have admitted.
		self.role_only = User.objects.create_user(
			username='roleonly', password='pw', email='role@example.com',
			role='admin',
		)
		self.role_only.is_staff = True
		self.role_only.is_superuser = False
		self.role_only.save()

		self.customer = User.objects.create_user(
			username='shopper', password='pw', role='customer',
		)

	def test_a_superuser_reaches_the_dashboard(self):
		self.client.force_login(self.superuser)
		response = self.client.get(reverse('admin_dashboard:dashboard_home'))
		self.assertEqual(response.status_code, 200)

	def test_role_admin_without_superuser_is_refused(self):
		self.assertEqual(self.role_only.role, 'admin')
		self.assertFalse(self.role_only.is_superuser)
		self.client.force_login(self.role_only)
		response = self.client.get(reverse('admin_dashboard:dashboard_home'))
		self.assertEqual(response.status_code, 302)
		self.assertNotEqual(
			response.url, reverse('admin_dashboard:dashboard_home'),
			'the gate redirected but stayed inside the dashboard',
		)

	def test_role_admin_without_superuser_is_refused_on_every_page(self):
		self.client.force_login(self.role_only)
		for name in DASHBOARD_PAGES:
			with self.subTest(page=name):
				response = self.client.get(reverse(f'admin_dashboard:{name}'))
				self.assertEqual(response.status_code, 302)

	def test_a_customer_is_refused(self):
		self.client.force_login(self.customer)
		for name in DASHBOARD_PAGES:
			with self.subTest(page=name):
				response = self.client.get(reverse(f'admin_dashboard:{name}'))
				self.assertEqual(response.status_code, 302)

	def test_anonymous_is_sent_to_the_login_page(self):
		for name in DASHBOARD_PAGES:
			with self.subTest(page=name):
				response = self.client.get(reverse(f'admin_dashboard:{name}'))
				self.assertEqual(response.status_code, 302)
				self.assertIn('login', response.url)
