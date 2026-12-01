"""Delivery admin is superuser-only.

The guard here used to accept `role == 'admin'`, so an account holding that role
with is_superuser=False could rewrite base prices, zone multipliers and delivery
locations for EVERY shop. Delivery pricing is what customers are charged, and a
role string is not a permission - it is settable from a staff screen or an
import.

These tests build exactly the account the old branch would have admitted, and
assert it is refused on every admin page it guards.
"""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from products.models import Category, Product
from stores.models import Store, StoreStatus
from stores.utils import get_default_store

# The registered views _guard() protects. Each mutates delivery configuration
# for every shop on the platform. (`delivery_cities` also calls the guard but is
# not routed, so it is not reachable and not listed here.)
GUARDED = (
    'delivery:delivery_pricing',
    'delivery:delivery_zones',
    'delivery:delivery_locations',
)


class DeliveryAdminAccessTests(TestCase):
	def setUp(self):
		User = get_user_model()
		self.superuser = User.objects.create_superuser(
			username='delsuper', password='pw', email='delsuper@example.com',
		)
		# The account the old guard admitted: admin role, not a superuser.
		self.role_only = User.objects.create_user(
			username='delrole', password='pw', email='delrole@example.com',
		)
		self.role_only.role = 'admin'
		self.role_only.is_staff = True
		self.role_only.is_superuser = False
		self.role_only.save()

		self.customer = User.objects.create_user(
			username='delcust', password='pw', email='delcust@example.com',
		)
		self.store = get_default_store()
		self.category = Category.objects.create(store=self.store, name='Guard')
		self.product = Product.objects.create(
			store=self.store, name='Guard Widget', price=Decimal('100.00'),
			description='d', category=self.category, stock=5, size='medium',
		)
		self.client = Client()

	def test_the_fixture_account_would_have_passed_the_old_guard(self):
		"""Guard against the fixture drifting into something harmless."""
		from .views import _guard

		class FakeRequest:
			user = self.role_only

		self.assertEqual(self.role_only.role, 'admin')
		self.assertFalse(self.role_only.is_superuser)
		self.assertFalse(
			_guard(FakeRequest()),
			'this account should NOT be admitted, and is the exact case the old '
			'guard let through',
		)

	def test_a_role_only_admin_is_refused_on_every_guarded_page(self):
		self.client.force_login(self.role_only)
		for name in GUARDED:
			response = self.client.get(reverse(name))
			self.assertIn(
				response.status_code, (302, 403, 404),
				f'{name} answered {response.status_code} to a non-superuser',
			)

	def test_a_customer_is_refused_on_every_guarded_page(self):
		self.client.force_login(self.customer)
		for name in GUARDED:
			response = self.client.get(reverse(name))
			self.assertIn(
				response.status_code, (302, 403, 404),
				f'{name} answered {response.status_code} to a customer',
			)

	def test_an_anonymous_visitor_is_refused(self):
		for name in GUARDED:
			response = self.client.get(reverse(name))
			self.assertIn(
				response.status_code, (302, 403, 404),
				f'{name} answered {response.status_code} anonymously',
			)

	def test_a_superuser_reaches_every_guarded_page(self):
		self.client.force_login(self.superuser)
		for name in GUARDED:
			response = self.client.get(reverse(name))
			self.assertEqual(
				response.status_code, 200,
				f'a superuser was refused {name}',
			)

	def test_the_checkout_quote_endpoint_stays_public(self):
		"""Checkout needs it. Guarding it would break buying, not protect it."""
		self.client.logout()
		response = self.client.get(reverse('delivery:delivery_quote_api'), {
			'state': 'Delta', 'lga': 'Warri South', 'size': 'medium',
		})
		self.assertEqual(response.status_code, 200)

	def test_the_delivery_dropdown_endpoints_stay_public(self):
		self.client.logout()
		for name in ('delivery:states_api', 'delivery:lgas_api', 'delivery:cities_api'):
			response = self.client.get(reverse(name), {'state': 'Delta'})
			self.assertEqual(
				response.status_code, 200,
				f'{name} is used by the checkout dropdown and must stay public',
			)