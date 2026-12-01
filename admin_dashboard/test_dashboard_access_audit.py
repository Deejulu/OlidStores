from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .urls import urlpatterns


def dashboard_screen_urls():
	"""Build a concrete URL for every screen registered under admin-dashboard."""
	for pattern in urlpatterns:
		if pattern.name is None:
			continue
		kwargs = {}
		for name, converter in pattern.pattern.converters.items():
			converter_name = converter.__class__.__name__
			if converter_name == 'IntConverter':
				kwargs[name] = 987654321
			elif converter_name == 'SlugConverter':
				kwargs[name] = 'access-audit-shop'
			else:
				kwargs[name] = 'access-audit-reference'
		yield pattern.name, reverse(
			f'admin_dashboard:{pattern.name}',
			kwargs=kwargs or None,
		)


class EveryAdminDashboardScreenIsSuperuserOnlyTests(TestCase):
	def setUp(self):
		user_model = get_user_model()
		self.role_only_admin = user_model.objects.create_user(
			username='audit-role-admin',
			password='password',
			role='admin',
			is_staff=True,
			is_superuser=False,
		)
		self.customer = user_model.objects.create_user(
			username='audit-customer',
			password='password',
			role='customer',
		)

	def assert_all_screens_refuse(self, user):
		self.client.force_login(user)
		for name, url in dashboard_screen_urls():
			with self.subTest(screen=name, username=user.username):
				response = self.client.get(url)
				if response.status_code == 405:
					response = self.client.post(url, data={})
				self.assertEqual(
					response.status_code,
					302,
					f'{name} did not redirect this non-superuser: {url}',
				)
				self.assertEqual(response.url, reverse('core:home'))

	def test_role_admin_is_refused_on_every_dashboard_screen(self):
		self.assertFalse(self.role_only_admin.is_superuser)
		self.assert_all_screens_refuse(self.role_only_admin)

	def test_customer_is_refused_on_every_dashboard_screen(self):
		self.assert_all_screens_refuse(self.customer)
