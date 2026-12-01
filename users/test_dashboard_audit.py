from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from orders.models import Order
from stores.models import Store, StoreMembership, StoreStatus
from users.models_notification import Notification


class CustomerDashboardAuditTests(TestCase):
	def setUp(self):
		user_model = get_user_model()
		self.vendor_buyer = user_model.objects.create_user(
			username='dashboard-vendor-buyer',
			password='password',
			role='customer',
		)
		self.other_customer = user_model.objects.create_user(
			username='dashboard-other-customer',
			password='password',
			role='customer',
		)
		self.store = Store.objects.create(
			name='Dashboard Vendor Shop',
			slug='dashboard-vendor-shop',
			owner=self.vendor_buyer,
			status=StoreStatus.ACTIVE,
		)
		StoreMembership.objects.create(
			user=self.vendor_buyer,
			store=self.store,
		)
		self.make_order(self.vendor_buyer, 'Buyer-owned order')
		self.make_order(self.other_customer, 'Other customer secret order')
		Notification.objects.create(
			user=self.vendor_buyer,
			title='Your order update',
			message='A private order notification.',
		)

	def make_order(self, user, full_name):
		return Order.objects.create(
			store=self.store,
			user=user,
			full_name=full_name,
			phone='0700000000',
			delivery_address='1 Buyer Street',
			total=Decimal('25.00'),
		)

	def test_vendor_who_buys_sees_only_their_customer_dashboard_data(self):
		self.client.force_login(self.vendor_buyer)
		response = self.client.get(reverse('users:dashboard'))

		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.context['order_count'], 1)
		self.assertEqual(
			response.context['unread_notifications'],
			Notification.objects.filter(user=self.vendor_buyer, is_read=False).count(),
		)
		self.assertEqual(response.context['address_count'], 0)
		self.assertNotContains(response, 'Other customer secret order')
		self.assertNotContains(response, 'Commission')
		self.assertNotContains(response, 'Platform revenue')
		self.assertNotContains(response, 'Dashboard Vendor Shop')

	def test_vendor_membership_can_reach_buyer_dashboard_without_customer_role(self):
		self.vendor_buyer.role = 'vendor'
		self.vendor_buyer.save(update_fields=['role'])
		self.client.force_login(self.vendor_buyer)

		response = self.client.get(reverse('users:dashboard'))

		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.context['order_count'], 1)

	def test_vendor_navigation_offers_vendor_and_customer_dashboards(self):
		self.client.force_login(self.vendor_buyer)
		response = self.client.get(reverse('core:home'))

		self.assertEqual(response.status_code, 200)
		self.assertContains(response, 'Vendor Dashboard')
		self.assertContains(response, '/accounts/dashboard/')

	def test_customer_without_membership_does_not_see_vendor_navigation(self):
		self.client.force_login(self.other_customer)
		response = self.client.get(reverse('core:home'))

		self.assertEqual(response.status_code, 200)
		self.assertNotContains(response, 'Vendor Dashboard')

	def test_role_only_admin_does_not_see_platform_admin_navigation(self):
		role_only_admin = get_user_model().objects.create_user(
			username='dashboard-role-admin',
			password='password',
			role='admin',
			is_staff=True,
			is_superuser=False,
		)
		self.client.force_login(role_only_admin)
		response = self.client.get(reverse('core:home'))

		self.assertEqual(response.status_code, 200)
		self.assertNotContains(response, 'href="/admin-dashboard/"')

	def test_superuser_sees_platform_admin_navigation(self):
		superuser = get_user_model().objects.create_superuser(
			username='dashboard-superuser',
			email='admin@example.com',
			password='password',
		)
		self.client.force_login(superuser)
		response = self.client.get(reverse('core:home'))

		self.assertEqual(response.status_code, 200)
		self.assertContains(response, 'href="/admin-dashboard/"')
