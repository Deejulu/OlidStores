"""Approving a shop requires the two things that can still go wrong.

  1. The vendor submitted it. A Draft shop is half-built, and approving a
     half-built shop puts a live storefront in front of customers.
  2. Paystack confirmed there is a payout account. Approving a shop whose bank
     details were refused produces a live shop that cannot be paid.

Neither is a formality: each of them is a way the approval queue used to contain
a shop nobody could actually action.

And because approving now requires a SUBMITTED shop, the vendor needs their own
submit step - otherwise the journey dead-ends with only an operator able to
submit.
"""

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from stores.models import Store, StoreMembership, StoreMembershipRole, StoreStatus, StoreStatusEvent


class ApprovalGateTests(TestCase):

	def setUp(self):
		User = get_user_model()
		self.admin = User.objects.create_superuser(
			username='gate-admin', password='pw', email='gate@example.test',
		)
		self.vendor = User.objects.create_user(username='gate-vendor', password='pw')
		self.store = Store.objects.create(
			name='Gate Shop', slug='gate-shop', owner=self.vendor,
			status=StoreStatus.DRAFT,
		)
		StoreMembership.objects.create(
			user=self.vendor, store=self.store, role=StoreMembershipRole.OWNER,
		)
		self.client.force_login(self.admin)
		self.status_url = reverse('stores_admin:admin_store_status', args=[self.store.slug])

	def approve(self):
		# Followed, so the assertion is that the operator SEES the reason on the
		# page rather than that a message object exists in memory.
		return self.client.post(self.status_url, {'action': 'approve'}, follow=True)

	def verify_payout(self):
		from django.utils import timezone

		self.store.payout_verified_at = timezone.now()
		self.store.account_number = '0123456789'
		self.store.save(update_fields=['payout_verified_at', 'account_number'])

	def submit(self):
		self.client.force_login(self.vendor)
		self.client.post(reverse('stores_vendor:payout_submit'))
		self.client.force_login(self.admin)
		self.store.refresh_from_db()

	# -- the gate ----------------------------------------------------------

	def test_a_draft_shop_cannot_be_approved(self):
		response = self.approve()
		self.store.refresh_from_db()
		self.assertEqual(self.store.status, StoreStatus.DRAFT)
		self.assertContains(response, 'has not been submitted')

	def test_a_submitted_shop_with_no_verified_payout_cannot_be_approved(self):
		self.store.status = StoreStatus.SUBMITTED
		self.store.save(update_fields=['status'])
		response = self.approve()
		self.store.refresh_from_db()
		self.assertEqual(self.store.status, StoreStatus.SUBMITTED)
		self.assertContains(response, 'no payout account confirmed by Paystack')

	def test_a_submitted_and_verified_shop_can_be_approved(self):
		self.store.status = StoreStatus.SUBMITTED
		self.store.save(update_fields=['status'])
		self.verify_payout()
		self.approve()
		self.store.refresh_from_db()
		self.assertEqual(self.store.status, StoreStatus.ACTIVE)

	def test_verified_details_alone_do_not_unlock_approval(self):
		"""Paystack confirming the account is not the same as the vendor being ready."""
		self.verify_payout()
		self.approve()
		self.store.refresh_from_db()
		self.assertEqual(self.store.status, StoreStatus.DRAFT)

	# -- the vendor's own submit step --------------------------------------

	def test_a_vendor_cannot_submit_before_paystack_confirms_their_account(self):
		self.client.force_login(self.vendor)
		response = self.client.post(reverse('stores_vendor:payout_submit'), follow=True)
		self.store.refresh_from_db()
		self.assertEqual(self.store.status, StoreStatus.DRAFT)
		self.assertContains(response, 'Confirm your payout account')

	def test_a_vendor_with_verified_details_can_submit(self):
		self.verify_payout()
		self.submit()
		self.assertEqual(self.store.status, StoreStatus.SUBMITTED)
		self.assertTrue(
			StoreStatusEvent.objects.filter(
				store=self.store, to_status=StoreStatus.SUBMITTED,
			).exists(),
			'the submission was not written to the status history the vendor reads',
		)

	def test_submitting_twice_is_harmless(self):
		self.verify_payout()
		self.submit()
		self.client.force_login(self.vendor)
		self.client.post(reverse('stores_vendor:payout_submit'))
		self.store.refresh_from_db()
		self.assertEqual(self.store.status, StoreStatus.SUBMITTED)

	def test_the_vendor_submit_is_post_only(self):
		self.verify_payout()
		self.client.force_login(self.vendor)
		self.assertEqual(
			self.client.get(reverse('stores_vendor:payout_submit')).status_code, 405
		)

	def test_a_customer_cannot_submit_someone_elses_shop(self):
		customer = get_user_model().objects.create_user(
			username='gate-customer', password='pw',
		)
		self.client.force_login(customer)
		self.client.post(reverse('stores_vendor:payout_submit'))
		self.store.refresh_from_db()
		self.assertEqual(self.store.status, StoreStatus.DRAFT)
