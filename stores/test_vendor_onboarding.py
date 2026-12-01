from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from stores.models import Store, StoreMembership, StoreMembershipRole, StoreStatus


@override_settings(VENDOR_MODE=True)
class VendorOnboardingTests(TestCase):
	def setUp(self):
		self.vendor = get_user_model().objects.create_user(
			username='onboarding-vendor',
			password='pw',
			email='vendor@example.test',
		)

	def application_data(self, **overrides):
		data = {
			'name': 'New Vendor Shop',
			'tagline': 'Handmade goods',
			'about': 'A small vendor shop.',
			'contact_email': 'shop@example.test',
			'contact_phone': '07000000000',
			'bank_name': 'Test Bank',
			'bank_code': '001',
			'account_number': '0123456789',
			'account_holder_name': 'Vendor Owner',
			'social_links_text': 'instagram=https://example.test/shop',
		}
		data.update(overrides)
		return data

	def test_anonymous_vendor_is_sent_to_login(self):
		response = self.client.get(reverse('stores_vendor:application'))
		self.assertEqual(response.status_code, 302)
		self.assertEqual(
			response.url,
			f"{reverse('users:login')}?next=/vendor/application/",
		)

	def test_application_is_dark_when_vendor_mode_is_off(self):
		with override_settings(VENDOR_MODE=False):
			response = self.client.get(reverse('stores_vendor:application'))
		self.assertEqual(response.status_code, 404)

	def test_shop_directory_links_to_vendor_onboarding(self):
		response = self.client.get(reverse('stores_platform:directory'))
		self.assertContains(response, reverse('stores_vendor:application'))

	def test_marketplace_navigation_links_are_visible_when_enabled(self):
		response = self.client.get(reverse('users:login'))
		self.assertContains(response, reverse('stores_platform:directory'))
		self.assertContains(response, reverse('stores_platform:catalog'))

	def test_marketplace_navigation_links_are_hidden_when_disabled(self):
		with override_settings(VENDOR_MODE=False):
			response = self.client.get(reverse('users:login'))
		self.assertNotContains(response, reverse('stores_platform:directory'))
		self.assertNotContains(response, reverse('stores_platform:catalog'))

	def test_vendor_can_save_an_incomplete_application_draft(self):
		self.client.force_login(self.vendor)
		response = self.client.post(
			reverse('stores_vendor:application'),
			{'name': 'Draft Shop', 'action': 'save_draft'},
		)
		self.assertRedirects(response, reverse('stores_vendor:application'))
		store = Store.objects.get(owner=self.vendor)
		self.assertEqual(store.status, StoreStatus.DRAFT)
		self.assertFalse(store.terms_accepted_at)

	def test_vendor_must_accept_terms_and_complete_payout_details_to_submit(self):
		self.client.force_login(self.vendor)
		response = self.client.post(
			reverse('stores_vendor:application'),
			self.application_data(
				action='submit',
				contact_phone='',
				bank_name='',
				bank_code='',
				account_number='',
				account_holder_name='',
			),
		)
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, 'You must accept the vendor terms')
		self.assertContains(response, 'This is required before you can submit')
		self.assertFalse(Store.objects.filter(owner=self.vendor).exists())

	def test_submission_records_terms_and_freezes_application(self):
		self.client.force_login(self.vendor)
		response = self.client.post(
			reverse('stores_vendor:application'),
			self.application_data(action='submit', terms_accepted='on'),
		)
		self.assertRedirects(response, reverse('stores_vendor:application'))
		store = Store.objects.get(owner=self.vendor)
		self.assertEqual(store.status, StoreStatus.SUBMITTED)
		self.assertEqual(store.terms_version_accepted, '1.0')
		self.assertIsNotNone(store.terms_accepted_at)

		response = self.client.post(
			reverse('stores_vendor:application'),
			self.application_data(name='Tampered Shop', action='save_draft'),
		)
		self.assertEqual(response.status_code, 200)
		store.refresh_from_db()
		self.assertEqual(store.name, 'New Vendor Shop')

	def test_application_uses_the_authenticated_owner_not_a_request_store_id(self):
		other = get_user_model().objects.create_user(
			username='different-owner', password='pw',
		)
		Store.objects.create(
			name='Private Applicant Shop',
			owner=other,
			status=StoreStatus.DRAFT,
		)
		self.client.force_login(self.vendor)
		response = self.client.get(reverse('stores_vendor:application'))
		self.assertEqual(response.status_code, 200)
		self.assertNotContains(response, 'Private Applicant Shop')


@override_settings(VENDOR_MODE=True, SPLIT_ENABLED=True)
class VendorPayoutCorrectionTests(TestCase):
	def setUp(self):
		self.vendor = get_user_model().objects.create_user(
			username='payout-vendor',
			password='pw',
			email='payout@example.test',
		)
		self.store = Store.objects.create(
			name='Payout Shop',
			owner=self.vendor,
			status=StoreStatus.VERIFICATION_FAILED,
			payout_verification_error='The bank account could not be verified.',
			paystack_subaccount_code='ACCT_test',
			contact_email='old@example.test',
			contact_phone='07000000000',
			bank_name='Old Bank',
			bank_code='001',
			account_number='0000000000',
			account_holder_name='Payout Vendor',
		)
		self.client.force_login(self.vendor)

	def correction_data(self, **overrides):
		data = {
			'name': self.store.name,
			'tagline': self.store.tagline,
			'about': self.store.about,
			'contact_email': self.store.contact_email,
			'contact_phone': self.store.contact_phone,
			'bank_name': 'Correct Bank',
			'bank_code': '002',
			'account_number': '1234567890',
			'account_holder_name': 'Payout Vendor',
			'social_links_text': '',
			'action': 'retry_payout',
		}
		data.update(overrides)
		return data

	@patch('stores.onboarding_views.ensure_split_group')
	@patch('stores.onboarding_views.PaystackClient')
	def test_vendor_can_correct_and_verify_their_payout_details(
		self, client_class, ensure_split_group,
	):
		client = client_class.return_value
		client.verify_settlement_account.return_value = SimpleNamespace(
			ok=True, reason='Payout account verified.',
		)
		self.client.post(
			reverse('stores_vendor:application'),
			self.correction_data(),
		)
		self.store.refresh_from_db()
		self.assertEqual(self.store.status, StoreStatus.ACTIVE)
		self.assertEqual(self.store.bank_code, '002')
		self.assertEqual(self.store.account_number, '1234567890')
		self.assertIsNotNone(self.store.payout_verified_at)
		self.assertTrue(
			StoreMembership.objects.filter(
				user=self.vendor,
				store=self.store,
				role=StoreMembershipRole.OWNER,
			).exists()
		)
		client.update_subaccount.assert_called_once()
		ensure_split_group.assert_called_once()
		client.verify_settlement_account.assert_called_once()
		response = self.client.get(reverse('stores_vendor:payments'))
		self.assertContains(response, 'Payout account status')
		self.assertContains(response, 'account ending in ****7890')
		self.assertNotContains(response, '1234567890')

	@patch('stores.onboarding_views.PaystackClient')
	def test_verification_failure_keeps_shop_private_with_reason(self, client_class):
		client = client_class.return_value
		client.verify_settlement_account.return_value = SimpleNamespace(
			ok=False, reason='Account number does not match.',
		)
		self.client.post(
			reverse('stores_vendor:application'),
			self.correction_data(),
		)
		self.store.refresh_from_db()
		self.assertEqual(self.store.status, StoreStatus.VERIFICATION_FAILED)
		self.assertEqual(
			self.store.payout_verification_error,
			'Account number does not match.',
		)
		self.assertFalse(
			StoreMembership.objects.filter(user=self.vendor, store=self.store).exists()
		)
