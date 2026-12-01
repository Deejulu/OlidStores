"""Tests for Super Admin oversight.

Oversight is cross-store by design and is the one place where that is correct.
What these tests pin down is the guard around it: only a superuser gets in,
every access is recorded, and "view as" grants nothing.
"""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from orders.models import Order, OrderItem
from products.models import Category, Product

from stores.models import Store, StoreMembership, StoreMembershipRole, StoreStatus, StoreStatusEvent

from .settings import set_commission_rate


class AdminOversightTestCase(TestCase):
	def setUp(self):
		self.User = get_user_model()
		self.root = self.User.objects.create_superuser(
			username='adminroot', password='password', email='root@example.com',
		)
		self.vendor = self.User.objects.create_user(username='advendor', password='pw')
		self.stranger = self.User.objects.create_user(username='adstranger', password='pw')

		self.shop = Store.objects.create(
			name='Oversee Shop', slug='oversee-shop', owner=self.vendor,
			status=StoreStatus.ACTIVE,
		)
		self.other = Store.objects.create(
			name='Other Oversight Shop', slug='other-oversight', owner=self.vendor,
			status=StoreStatus.ACTIVE,
		)
		StoreMembership.objects.create(
			user=self.vendor, store=self.shop, role=StoreMembershipRole.OWNER,
		)
		self.cat = Category.objects.create(store=self.shop, name='Things')
		self.product = Product.objects.create(
			store=self.shop, name='Oversee Widget', price=Decimal('100.00'),
			description='d', category=self.cat, stock=10,
		)
		order = Order.objects.create(
			store=self.shop, full_name='Buyer', phone='0700',
			delivery_address='a', total=Decimal('0.00'), status='Completed',
		)
		OrderItem.objects.create(
			order=order, product=self.product, quantity=2, price=Decimal('100.00'),
		)
		order.total = Decimal('200.00')
		order.save(update_fields=['total'])
		self.order = order
		set_commission_rate('10.00')

	def as_root(self):
		self.client.force_login(self.root)


@override_settings(VENDOR_MODE=True)
class AccessTests(AdminOversightTestCase):
	def test_a_superuser_can_see_every_shop(self):
		self.as_root()
		response = self.client.get(reverse('stores_admin:admin_business_owners'))
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, 'Oversee Shop')
		self.assertContains(response, 'Other Oversight Shop')

	def test_a_vendor_cannot_reach_admin_oversight(self):
		self.client.force_login(self.vendor)
		response = self.client.get(reverse('stores_admin:admin_business_owners'))
		self.assertIn(response.status_code, (302, 403, 404))

	def test_an_ordinary_user_cannot_reach_admin_oversight(self):
		self.client.force_login(self.stranger)
		response = self.client.get(reverse('stores_admin:admin_business_owners'))
		self.assertNotEqual(response.status_code, 200)

	def test_an_anonymous_visitor_cannot_reach_admin_oversight(self):
		response = self.client.get(reverse('stores_admin:admin_business_owners'))
		self.assertNotEqual(response.status_code, 200)

	def test_a_staff_member_is_not_enough(self):
		"""is_staff is not is_superuser. The admin dashboard is staff-accessible;
	 the cross-store oversight of other people's shops is not."""
		staff = self.User.objects.create_user(
			username='juststaff', password='pw', is_staff=True,
		)
		self.client.force_login(staff)
		response = self.client.get(reverse('stores_admin:admin_business_owners'))
		self.assertNotEqual(response.status_code, 200)


@override_settings(VENDOR_MODE=True)
class AuditTests(AdminOversightTestCase):
	def test_opening_a_shop_records_an_audit_event(self):
		self.as_root()
		before = StoreStatusEvent.objects.count()
		self.client.get(reverse('stores_admin:admin_store', args=[self.shop.slug]))
		self.assertEqual(StoreStatusEvent.objects.count(), before + 1)
		event = StoreStatusEvent.objects.first()
		self.assertEqual(event.note, 'admin_viewed_store')
		self.assertEqual(event.actor_id, self.root.pk)

	def test_viewing_as_a_vendor_records_an_audit_event(self):
		self.as_root()
		self.client.get(reverse('stores_admin:admin_view_as', args=[self.shop.slug]))
		notes = list(StoreStatusEvent.objects.values_list('note', flat=True))
		self.assertIn('admin_viewed_as_vendor', notes)

	def test_the_event_records_who_looked(self):
		self.as_root()
		self.client.get(reverse('stores_admin:admin_view_as', args=[self.shop.slug]))
		event = StoreStatusEvent.objects.filter(note='admin_viewed_as_vendor').first()
		self.assertEqual(event.actor.username, 'adminroot')


@override_settings(VENDOR_MODE=True)
class DrilldownTests(AdminOversightTestCase):
	def test_the_drilldown_shows_the_four_ledger_numbers(self):
		self.as_root()
		response = self.client.get(reverse('stores_admin:admin_store', args=[self.shop.slug]))
		body = response.content.decode()
		self.assertIn('200.00', body)   # gross
		self.assertIn('20.00', body)    # commission
		self.assertIn('180.00', body)   # net

	def test_the_drilldown_does_not_leak_another_shops_orders(self):
		other_order = Order.objects.create(
			store=self.other, full_name='Other Buyer', phone='0700',
			delivery_address='b', total=Decimal('999.00'), status='Completed',
		)
		self.as_root()
		response = self.client.get(reverse('stores_admin:admin_store', args=[self.shop.slug]))
		self.assertNotContains(response, other_order.number)

	def test_an_unknown_shop_is_a_404(self):
		self.as_root()
		response = self.client.get(reverse('stores_admin:admin_store', args=['nope']))
		self.assertEqual(response.status_code, 404)


@override_settings(VENDOR_MODE=True)
class StatusChangeTests(AdminOversightTestCase):
	def test_suspending_hides_the_shop_publicly(self):
		self.shop.is_listed_in_directory = True
		self.shop.save()
		self.as_root()
		self.client.post(
			reverse('stores_admin:admin_store_status', args=[self.shop.slug]),
			{'action': 'suspend', 'note': 'Chargeback rate'},
		)
		self.shop.refresh_from_db()
		self.assertEqual(self.shop.status, StoreStatus.SUSPENDED)

		self.client.logout()
		self.assertNotContains(
			self.client.get(reverse('stores_platform:directory')), 'Oversee Shop'
		)
		self.assertEqual(
			self.client.get(reverse('stores:shop_home', args=[self.shop.slug])).status_code,
			404,
		)

	def test_approving_moves_to_payout_setup_not_public(self):
		self.shop.status = StoreStatus.SUBMITTED
		self.shop.save()
		self.as_root()
		self.client.post(
			reverse('stores_admin:admin_store_status', args=[self.shop.slug]),
			{'action': 'approve'},
		)
		self.shop.refresh_from_db()
		self.assertEqual(
			self.shop.status, StoreStatus.PAYOUT_SETUP_PENDING,
			'approving must not publish an unconfigured shop',
		)

	def test_reactivating_makes_the_shop_public_again(self):
		self.shop.status = StoreStatus.SUSPENDED
		self.shop.save()
		self.as_root()
		self.client.post(
			reverse('stores_admin:admin_store_status', args=[self.shop.slug]),
			{'action': 'reactivate'},
		)
		self.shop.refresh_from_db()
		self.assertEqual(self.shop.status, StoreStatus.ACTIVE)

	def test_the_status_event_records_the_previous_status(self):
		self.as_root()
		self.client.post(
			reverse('stores_admin:admin_store_status', args=[self.shop.slug]),
			{'action': 'suspend', 'note': 'Fraud review'},
		)
		event = StoreStatusEvent.objects.filter(to_status=StoreStatus.SUSPENDED).first()
		self.assertEqual(event.from_status, StoreStatus.ACTIVE)
		self.assertEqual(event.note, 'Fraud review')
		self.assertEqual(event.actor_id, self.root.pk)

	def test_a_vendor_cannot_change_a_shops_status(self):
		self.client.force_login(self.vendor)
		self.client.post(
			reverse('stores_admin:admin_store_status', args=[self.shop.slug]),
			{'action': 'suspend'},
		)
		self.shop.refresh_from_db()
		self.assertEqual(self.shop.status, StoreStatus.ACTIVE)

	def test_an_unknown_action_is_refused(self):
		self.as_root()
		self.client.post(
			reverse('stores_admin:admin_store_status', args=[self.shop.slug]),
			{'action': 'delete-everything'},
		)
		self.shop.refresh_from_db()
		self.assertEqual(self.shop.status, StoreStatus.ACTIVE)


@override_settings(VENDOR_MODE=True)
class ViewAsTests(AdminOversightTestCase):
	def test_view_as_shows_the_vendors_own_data(self):
		self.as_root()
		response = self.client.get(reverse('stores_admin:admin_view_as', args=[self.shop.slug]))
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, 'Oversee Widget')

	def test_view_as_is_read_only_and_says_so(self):
		self.as_root()
		response = self.client.get(reverse('stores_admin:admin_view_as', args=[self.shop.slug]))
		self.assertContains(response, 'Read only')
		self.assertNotContains(response, '<form method="post"')

	def test_view_as_does_not_grant_the_vendors_permissions(self):
		"""It is a rendered page, not a session switch."""
		self.as_root()
		self.client.get(reverse('stores_admin:admin_view_as', args=[self.shop.slug]))
		self.assertEqual(
			self.client.session.get('_auth_user_id'),
			str(self.root.pk),
			'view-as must not switch identity',
		)
		self.assertNotEqual(
			self.client.session.get('_auth_user_id'),
			str(self.vendor.pk),
		)

	def test_view_as_only_shows_that_shop(self):
		self.as_root()
		response = self.client.get(reverse('stores_admin:admin_view_as', args=[self.shop.slug]))
		self.assertNotContains(response, 'Other Oversight Shop')


@override_settings(VENDOR_MODE=True)
class CommissionAdminTests(AdminOversightTestCase):
	def test_the_rate_can_be_changed_by_an_admin(self):
		self.as_root()
		self.client.post(reverse('stores_admin:admin_commission'), {'commission_rate': '7.50'})
		self.assertEqual(commission_rate_value(), Decimal('7.50'))

	def test_an_out_of_range_rate_is_refused(self):
		self.as_root()
		self.client.post(reverse('stores_admin:admin_commission'), {'commission_rate': '250'})
		self.assertEqual(commission_rate_value(), Decimal('10.00'))

	def test_a_vendor_cannot_change_the_commission(self):
		self.client.force_login(self.vendor)
		self.client.post(reverse('stores_admin:admin_commission'), {'commission_rate': '99'})
		self.assertEqual(commission_rate_value(), Decimal('10.00'))

	def test_the_page_states_the_rate_applies_to_future_sales_only(self):
		self.as_root()
		response = self.client.get(reverse('stores_admin:admin_commission'))
		self.assertContains(response, 'future sales only')


def commission_rate_value():
	from .settings import commission_rate
	return commission_rate()