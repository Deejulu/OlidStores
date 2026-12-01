from decimal import Decimal
from datetime import timedelta
from urllib.parse import urlencode

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from orders.models import Order
from products.models import Category, Product
from stores.models import Store, StoreStatus
from users.models_activity import Activity


class AdminActivityTests(TestCase):
	def setUp(self):
		User = get_user_model()
		self.admin = User.objects.create_superuser(
			username='activityadmin', password='pw', email='admin@example.com',
		)
		self.customer = User.objects.create_user(
			username='activitybuyer', password='pw', email='buyer@example.com',
		)
		self.other_customer = User.objects.create_user(
			username='otherbuyer', password='pw',
		)
		self.vendor = User.objects.create_user(username='activityvendor', password='pw')
		self.first_shop = Store.objects.create(
			name='First Activity Shop', slug='first-activity-shop',
			owner=self.vendor, status=StoreStatus.ACTIVE, is_listed_in_directory=True,
		)
		self.second_shop = Store.objects.create(
			name='Second Activity Shop', slug='second-activity-shop',
			owner=self.vendor, status=StoreStatus.ACTIVE, is_listed_in_directory=True,
		)
		self.hidden_shop = Store.objects.create(
			name='Hidden Activity Shop', slug='hidden-activity-shop',
			owner=self.vendor, status=StoreStatus.ACTIVE, is_listed_in_directory=False,
		)
		category = Category.objects.create(store=self.first_shop, name='Activity Category')
		self.product = Product.objects.create(
			store=self.first_shop, name='First Shop Product',
			price=Decimal('25.00'), description='Test product',
			category=category, stock=5,
		)
		self.order = Order.objects.create(
			store=self.first_shop, user=self.customer, full_name='Activity Buyer',
			phone='07000000000', email='buyer@example.com',
			delivery_address='Test address', total=Decimal('25.00'),
		)
		Activity.objects.create(
			user=self.customer, store=self.first_shop, activity_type='view',
			product=self.product,
		)
		Activity.objects.create(
			user=self.other_customer, store=self.second_shop, activity_type='cart_add',
		)
		Activity.objects.create(
			user=self.customer, store=self.first_shop, activity_type='order',
			order_id=self.order.pk,
		)

	def _url(self, **params):
		url = reverse('stores_admin:admin_activity')
		return f'{url}?{urlencode(params)}' if params else url

	def _as_admin(self):
		self.client.force_login(self.admin)


@override_settings(VENDOR_MODE=True)
class EnabledAdminActivityTests(AdminActivityTests):
	def setUp(self):
		super().setUp()
		self._as_admin()

	def test_admin_sees_activity_from_every_shop_and_customer_identity(self):
		response = self.client.get(self._url())

		self.assertEqual(response.status_code, 200)
		self.assertContains(response, 'First Activity Shop')
		self.assertContains(response, 'Second Activity Shop')
		self.assertContains(response, 'activitybuyer')
		self.assertContains(response, 'buyer@example.com')
		self.assertContains(response, self.order.number)
		self.assertEqual(response.context['summary'], {
			'total_events': 3,
			'distinct_customers': 2,
			'distinct_shops': 2,
			'events_last_7_days': 3,
		})

	def test_shop_filter_narrows_activity_and_summary(self):
		response = self.client.get(self._url(shop=self.first_shop.pk))

		self.assertEqual(response.status_code, 200)
		self.assertContains(response, 'First Activity Shop')
		self.assertNotContains(response, 'otherbuyer')
		self.assertEqual(response.context['summary']['total_events'], 2)
		self.assertEqual(response.context['summary']['distinct_shops'], 1)

	def test_activity_type_filter_narrows_activity_and_summary(self):
		response = self.client.get(self._url(type='cart_add'))

		self.assertEqual(response.status_code, 200)
		self.assertContains(response, 'otherbuyer')
		self.assertNotContains(response, 'activitybuyer')
		self.assertEqual(response.context['summary']['total_events'], 1)
		self.assertEqual(response.context['summary']['distinct_customers'], 1)

	def test_last_7_days_metric_uses_the_filtered_activity(self):
		Activity.objects.filter(
			store=self.first_shop, activity_type='view',
		).update(timestamp=timezone.now() - timedelta(days=8))

		response = self.client.get(self._url(shop=self.first_shop.pk))

		self.assertEqual(response.context['summary']['total_events'], 2)
		self.assertEqual(response.context['summary']['events_last_7_days'], 1)

	def test_one_shops_activity_never_appears_under_another_shops_filter(self):
		response = self.client.get(self._url(shop=self.second_shop.pk))

		self.assertEqual(response.status_code, 200)
		self.assertContains(response, 'otherbuyer')
		self.assertNotContains(response, 'activitybuyer')
		self.assertNotContains(response, 'First Shop Product')

	def test_shop_filter_choices_only_include_active_public_shops(self):
		response = self.client.get(self._url())
		shop_choices = list(response.context['shops'])

		choice_ids = {shop.pk for shop in shop_choices}
		self.assertTrue({self.first_shop.pk, self.second_shop.pk}.issubset(choice_ids))
		self.assertNotIn(self.hidden_shop.pk, choice_ids)
		self.assertTrue(all(
			shop.status == StoreStatus.ACTIVE and shop.is_listed_in_directory
			for shop in shop_choices
		))
		self.assertNotContains(response, 'Hidden Activity Shop')

	def test_ordinary_user_and_anonymous_visitor_are_refused(self):
		self.client.force_login(self.customer)
		self.assertNotEqual(self.client.get(self._url()).status_code, 200)

		self.client.logout()
		self.assertNotEqual(self.client.get(self._url()).status_code, 200)


@override_settings(VENDOR_MODE=False)
class DisabledAdminActivityTests(AdminActivityTests):
	def test_activity_is_404_when_vendor_mode_is_off(self):
		self._as_admin()
		self.assertEqual(self.client.get(self._url()).status_code, 404)


@override_settings(VENDOR_MODE=True)
class EnabledFlagAdminActivityTests(AdminActivityTests):
	def test_activity_is_200_when_vendor_mode_is_on(self):
		self._as_admin()
		self.assertEqual(self.client.get(self._url()).status_code, 200)
