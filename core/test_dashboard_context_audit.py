from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import RequestFactory, TestCase

from stores.models import Store, StoreMembership, StoreStatus
from users.models_notification import Notification

from .context_processors import customer_notifications


class CustomerNotificationMembershipTests(TestCase):
	def setUp(self):
		cache.clear()
		user_model = get_user_model()
		self.vendor = user_model.objects.create_user(
			username='notification-vendor',
			password='password',
			role='vendor',
		)
		store = Store.objects.create(
			name='Notification Vendor Shop',
			slug='notification-vendor-shop',
			owner=self.vendor,
			status=StoreStatus.ACTIVE,
		)
		StoreMembership.objects.create(user=self.vendor, store=store)
		Notification.objects.create(
			user=self.vendor,
			title='Order update',
			message='Your order has shipped.',
		)
		self.request = RequestFactory().get('/')
		self.request.user = self.vendor

	def tearDown(self):
		cache.clear()

	def test_vendor_membership_enables_customer_notification_badge(self):
		context = customer_notifications(self.request)

		self.assertTrue(context['has_vendor_membership'])
		self.assertEqual(context['customer_unread_notifications'], 1)
