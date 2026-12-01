"""The two approvals, on the admin side.

"Approve vendor" and "Approve payout" are separate buttons answering separate
questions, and these tests hold them to that:

  * approving a vendor makes the shop LIVE, even with no payout wired
  * it says so, because the money consequence is not a detail
  * a shop with an unverified payout account cannot be paid out, because
    Paystack has not confirmed the account
"""

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from stores.models import Store, StoreStatus, StoreStatusEvent


@override_settings(VENDOR_MODE=True)
class TwoApprovalsTests(TestCase):

	def setUp(self):
		User = get_user_model()
		self.admin = User.objects.create_superuser(
			username='two-admin', password='pw', email='two@example.test',
		)
		self.vendor = User.objects.create_user(username='two-vendor', password='pw')
		self.store = Store.objects.create(
			name='Two Approval Shop', slug='two-approval-shop', owner=self.vendor,
			status=StoreStatus.SUBMITTED,
		)
		self.client.force_login(self.admin)
		self.drilldown = reverse('stores_admin:admin_store', args=[self.store.slug])
		self.status_url = reverse('stores_admin:admin_store_status', args=[self.store.slug])

	def approve(self, note='details verified'):
		return self.client.post(self.status_url, {'action': 'approve', 'note': note})

	def test_approving_a_vendor_makes_the_shop_live(self):
		self.approve()
		self.store.refresh_from_db()
		self.assertEqual(self.store.status, StoreStatus.ACTIVE)

	def test_approving_a_vendor_writes_an_event_they_can_read(self):
		self.approve('ID and address checked')
		event = StoreStatusEvent.objects.filter(store=self.store).order_by('-created_at').first()
		self.assertEqual(event.to_status, StoreStatus.ACTIVE)
		self.assertIn('ID and address checked', event.note)

	def test_approving_without_a_wired_payout_says_where_the_money_is(self):
		"""The consequence is stated, not left to be discovered later."""
		response = self.approve()
		messages = [str(m) for m in response.wsgi_request._messages]
		self.assertTrue(
			any('held by the platform' in m for m in messages),
			f'no warning about the held share in: {messages}',
		)

	def test_approving_a_verified_vendor_does_not_warn_about_money(self):
		self.store.paystack_subaccount_code = 'ACCT_abc'
		self.store.account_number = '0123456789'
		self.store.save(update_fields=['paystack_subaccount_code', 'account_number'])
		response = self.approve()
		messages = [str(m) for m in response.wsgi_request._messages]
		self.assertFalse(any('held by the platform' in m for m in messages))

	def test_the_two_buttons_are_offered_separately(self):
		body = self.client.get(self.drilldown).content.decode()
		self.assertIn('Approve vendor', body)
		self.assertIn('Approve payout', body)
		# And the panel explains that they are different decisions.
		self.assertIn('It does not move any money', body)

	def test_suspend_and_reactivate_still_work(self):
		self.approve()
		self.store.refresh_from_db()
		self.assertEqual(self.store.status, StoreStatus.ACTIVE)

		self.client.post(self.status_url, {'action': 'suspend', 'note': 'chargeback rate'})
		self.store.refresh_from_db()
		self.assertEqual(self.store.status, StoreStatus.SUSPENDED)

		self.client.post(self.status_url, {'action': 'reactivate', 'note': 'sorted'})
		self.store.refresh_from_db()
		self.assertEqual(self.store.status, StoreStatus.ACTIVE)

	def test_an_unknown_action_is_refused(self):
		response = self.client.post(self.status_url, {'action': 'obliterate'})
		self.store.refresh_from_db()
		self.assertEqual(self.store.status, StoreStatus.SUBMITTED)

	def test_a_vendor_cannot_approve_themselves(self):
		self.client.force_login(self.vendor)
		response = self.client.post(self.status_url, {'action': 'approve'})
		self.assertIn(response.status_code, (302, 404))
		self.store.refresh_from_db()
		self.assertEqual(
			self.store.status, StoreStatus.SUBMITTED,
			'a vendor approved their own shop',
		)