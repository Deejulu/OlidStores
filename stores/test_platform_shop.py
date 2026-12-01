"""The platform's own shop is not a vendor waiting for approval.

Two things are asserted here, and both are about a person reading a page and
drawing the wrong conclusion:

  * the vendors list marks the operator's own shop, so it never reads as a
    vendor queued for approval
  * the payout section on that shop EXPLAINS itself instead of hiding, because
    the owner intends to change the bank account behind their Paystack account
    and a hidden page could become needed again with nothing to say so
"""

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from stores.models import Store, StoreMembership, StoreMembershipRole, StoreStatus
from stores.utils import get_default_store


@override_settings(VENDOR_MODE=True)
class PlatformShopIsNotAVendorTests(TestCase):

	def setUp(self):
		User = get_user_model()
		# The first superuser is auto-granted the platform shop, exactly like
		# the real admin account.
		self.admin = User.objects.create_superuser(
			username='ps-admin', password='pw', email='ps@example.test',
		)
		self.platform_shop = get_default_store()
		self.vendor = User.objects.create_user(username='ps-vendor', password='pw')
		self.vendor_shop = Store.objects.create(
			name='PS Vendor Shop', slug='ps-vendor-shop', owner=self.vendor,
			status=StoreStatus.ACTIVE,
		)
		StoreMembership.objects.create(
			user=self.vendor, store=self.vendor_shop,
			role=StoreMembershipRole.OWNER,
		)
		self.client.force_login(self.admin)

	def test_the_vendors_list_marks_the_platform_shop(self):
		response = self.client.get(reverse('stores_admin:admin_business_owners'))
		self.assertEqual(response.status_code, 200)
		flags = {r['store'].pk: r['is_platform_shop'] for r in response.context['rows']}
		self.assertTrue(flags[self.platform_shop.pk])
		self.assertFalse(flags[self.vendor_shop.pk])
		self.assertContains(response, 'your platform shop')

	def test_the_payout_section_explains_rather_than_disappears(self):
		response = self.client.get(reverse('stores_vendor:payout'))
		self.assertEqual(response.status_code, 200)
		self.assertTrue(response.context['is_platform_shop'])
		self.assertContains(response, 'No payout account is needed')
		# It explains, and says nothing is pending - it does not pretend the
		# form is missing.
		self.assertContains(response, 'nothing is waiting on you')
		self.assertNotIn('accountHolder', response.content.decode())

	def test_a_real_vendor_still_gets_the_form(self):
		self.client.force_login(self.vendor)
		response = self.client.get(reverse('stores_vendor:payout'))
		self.assertEqual(response.status_code, 200)
		self.assertFalse(response.context['is_platform_shop'])
		body = response.content.decode()
		self.assertIn('accountHolder', body)
		self.assertIn('accountNumber', body)
		self.assertIn('bankSelect', body)