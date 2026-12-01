"""The operator is the verification.

The flow this pins, after live probing showed Paystack cannot verify a Nigerian
account number:

  1. the vendor saves their bank details and submits their shop, with NO tick
  2. the operator confirms the account against the bank, then Approve payout
  3. that creates the Paystack subaccount
  4. only THEN does the vendor see the tick

So: no tick before approval, and approval needs bank details but not a tick.
"""

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from stores.models import Store, StoreMembership, StoreMembershipRole, StoreStatus


class OperatorVerifiesTests(TestCase):

	def setUp(self):
		User = get_user_model()
		self.admin = User.objects.create_superuser(
			username='op-admin', password='pw', email='op@example.test',
		)
		self.vendor = User.objects.create_user(username='op-vendor', password='pw')
		self.store = Store.objects.create(
			name='Op Shop', slug='op-shop', owner=self.vendor,
			status=StoreStatus.DRAFT,
		)
		StoreMembership.objects.create(
			user=self.vendor, store=self.store, role=StoreMembershipRole.OWNER,
		)
		self.payout_url = reverse('stores_vendor:payout')
		self.save_url = reverse('stores_vendor:payout_save')
		self.submit_url = reverse('stores_vendor:payout_submit')
		self.status_url = reverse('stores_admin:admin_store_status', args=[self.store.slug])

	def save_details(self, **extra):
		payload = {
			'account_holder_name': 'ADA OKAFOR',
			'account_number': '0123456789',
			'bank_code': '044',
			'bank_name': 'Access Bank',
		}
		payload.update(extra)
		return self.client.post(self.save_url, payload)

	def submit(self):
		self.client.force_login(self.vendor)
		return self.client.post(self.submit_url, follow=True)

	# -- step 1: the vendor saves and submits with no tick ------------------

	def test_the_vendor_can_save_details_with_no_tick_anywhere(self):
		self.client.force_login(self.vendor)
		self.save_details()
		self.store.refresh_from_db()
		self.assertEqual(self.store.account_number, '0123456789')
		self.assertEqual(
			self.store.paystack_subaccount_code, '',
			'nothing may be created at Paystack while the vendor is typing',
		)
		self.assertIsNone(self.store.payout_verified_at)

	def test_no_tick_is_shown_before_an_operator_approves(self):
		self.client.force_login(self.vendor)
		self.save_details()
		response = self.client.get(self.payout_url)
		self.assertFalse(response.context['verified'])
		self.assertNotContains(response, 'has been approved and your bank details')

	def test_the_vendor_can_submit_with_only_their_details_saved(self):
		self.client.force_login(self.vendor)
		self.save_details()
		self.submit()
		self.store.refresh_from_db()
		self.assertEqual(
			self.store.status, StoreStatus.SUBMITTED,
			'a vendor with bank details saved could not submit their shop',
		)

	def test_submitting_without_any_details_is_refused(self):
		response = self.submit()
		self.store.refresh_from_db()
		self.assertEqual(self.store.status, StoreStatus.DRAFT)
		self.assertContains(response, 'Save your payout details before submitting')

	# -- step 2: the operator approves --------------------------------------

	def test_approval_needs_submitted_and_bank_details(self):
		self.client.force_login(self.vendor)
		self.save_details()
		self.submit()
		self.store.refresh_from_db()
		self.store.status = StoreStatus.SUBMITTED
		self.store.save(update_fields=['status'])

		self.client.force_login(self.admin)
		self.client.post(self.status_url, {'action': 'approve'})
		self.store.refresh_from_db()
		self.assertEqual(self.store.status, StoreStatus.ACTIVE)

	def test_approval_is_refused_without_bank_details(self):
		self.store.status = StoreStatus.SUBMITTED
		self.store.save(update_fields=['status'])
		self.client.force_login(self.admin)
		response = self.client.post(self.status_url, {'action': 'approve'}, follow=True)
		self.store.refresh_from_db()
		self.assertEqual(self.store.status, StoreStatus.SUBMITTED)
		self.assertContains(response, 'no bank details saved yet')

	# -- step 4: the tick appears once the payout is approved ---------------

	def test_the_tick_appears_once_a_subaccount_exists(self):
		self.store.paystack_subaccount_code = 'ACCT_abc'
		self.store.account_number = '0123456789'
		self.store.bank_code = '044'
		self.store.account_holder_name = 'ADA OKAFOR'
		self.store.save()
		self.client.force_login(self.vendor)
		response = self.client.get(self.payout_url)
		self.assertTrue(response.context['verified'])
		self.assertContains(response, 'has been approved and your bank details')

	# -- and nothing claims Paystack verified anything ----------------------

	def test_the_page_never_claims_paystack_confirmed_the_account(self):
		"""The phrase would be a lie, and a vendor would rely on it."""
		self.store.paystack_subaccount_code = 'ACCT_abc'
		self.store.save()
		self.client.force_login(self.vendor)
		body = self.client.get(self.payout_url).content.decode()
		for claim in ('Paystack confirmed', 'Verified by Paystack', 'Check with Paystack'):
			with self.subTest(claim=claim):
				self.assertNotIn(claim, body)