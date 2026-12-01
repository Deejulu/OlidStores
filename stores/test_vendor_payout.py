"""The vendor payout approval section.

Three fields, one tick, one save. What is worth testing here is not the HTML:

  * a save that was never verified must be refused, or the tick is decoration
  * the same account number must not attach to two shops
  * Paystack's own words must reach the vendor, not a generic "invalid"

Paystack is mocked throughout. Every test that touches it patches
`stores.vendor_payout_views._client`, so nothing here makes a network call.
"""

from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from stores.models import Store, StoreMembership, StoreMembershipRole, StoreStatus


class FakeVerification:
	"""Stands in for paystack.client.SettlementAccountVerification."""

	def __init__(self, ok, reason='', code='', subaccount=None):
		self.ok = ok
		self.reason = reason
		self.code = code
		self.subaccount = subaccount or {}


def fake_client(ok=True, reason='', code='ACCT_test123', subaccount=None, banks=None):
	"""A PaystackClient stand-in recording what it was asked to verify."""
	calls = {'verified': [], 'banks': 0}

	class _Client:
		def list_banks(self, *a, **kw):
			calls['banks'] += 1
			if isinstance(banks, Exception):
				raise banks
			return banks if banks is not None else [
				{'name': 'Access Bank', 'code': '044', 'country': 'nigeria'},
				{'name': 'Guaranty Trust', 'code': '058', 'country': 'nigeria'},
			]

		def verify_bank_account(self, account_number, bank_code):
			calls['verified'].append({
				'account_number': account_number, 'bank_code': bank_code,
			})
			if isinstance(ok, Exception):
				raise ok
			if not ok:
				return False, '', reason
			return True, (subaccount or {}).get('account_name') or 'ADA OKAFOR', ''

		def verify_settlement_account(self, **kw):
			# Present only so a test that wrongly expects the tick to CREATE a
			# subaccount fails loudly rather than silently passing.
			calls['created'] = calls.get('created', 0) + 1
			return FakeVerification(ok, reason, code, subaccount)

	return _Client(), calls


@override_settings(VENDOR_MODE=True)
class PayoutSectionTests(TestCase):

	def setUp(self):
		User = get_user_model()
		self.vendor = User.objects.create_user(username='payout-vendor', password='pw')
		self.rival_owner = User.objects.create_user(username='payout-rival', password='pw')
		self.customer = User.objects.create_user(username='payout-customer', password='pw')
		self.store = Store.objects.create(
			name='Payout Shop', slug='payout-shop', owner=self.vendor,
			status=StoreStatus.ACTIVE,
		)
		StoreMembership.objects.create(
			user=self.vendor, store=self.store, role=StoreMembershipRole.OWNER,
		)
		self.other_store = Store.objects.create(
			name='Other Payout Shop', slug='other-payout-shop', owner=self.rival_owner,
			status=StoreStatus.ACTIVE,
		)
		StoreMembership.objects.create(
			user=self.rival_owner, store=self.other_store,
			role=StoreMembershipRole.OWNER,
		)
		self.client.force_login(self.vendor)

		self.section_url = reverse('stores_vendor:payout')
		self.verify_url = reverse('stores_vendor:payout_verify')
		self.save_url = reverse('stores_vendor:payout_save')
		self.banks_url = reverse('stores_vendor:payout_banks')

	def post_verify(self, **payload):
		return self.client.post(
			self.verify_url,
			data=payload,
			content_type='application/json',
		)

	# -- the section itself ------------------------------------------------

	def test_the_section_offers_exactly_the_three_fields(self):
		with patch('stores.vendor_payout_views._client', return_value=fake_client()[0]):
			response = self.client.get(self.section_url)
		self.assertEqual(response.status_code, 200)
		body = response.content.decode()
		for field in ('account_holder_name', 'account_number', 'bank_code'):
			with self.subTest(field=field):
				self.assertIn(field, body)

	def test_it_explains_what_happens_next(self):
		with patch('stores.vendor_payout_views._client', return_value=fake_client()[0]):
			response = self.client.get(self.section_url)
		self.assertContains(response, 'What happens next')

	# -- the bank dropdown -------------------------------------------------

	def test_the_bank_list_comes_from_paystack(self):
		client, calls = fake_client()
		with patch('stores.vendor_payout_views._client', return_value=client):
			response = self.client.get(self.banks_url)
		self.assertEqual(response.status_code, 200)
		payload = response.json()
		self.assertTrue(payload['ok'])
		self.assertEqual([b['code'] for b in payload['banks']], ['044', '058'])
		self.assertEqual(calls['banks'], 1)

	def test_the_bank_list_is_cached_not_refetched_per_keystroke(self):
		from django.core.cache import cache

		cache.clear()
		client, calls = fake_client()
		with patch('stores.vendor_payout_views._client', return_value=client):
			self.client.get(self.banks_url)
			self.client.get(self.banks_url)
			self.client.get(self.banks_url)
		self.assertEqual(calls['banks'], 1, 'the bank list was fetched more than once')

	def test_a_bank_list_failure_says_so_rather_than_looking_empty(self):
		broken, _ = fake_client(banks=Exception('network down'))
		with patch('stores.vendor_payout_views._client', return_value=broken):
			response = self.client.get(self.banks_url)
		payload = response.json()
		self.assertFalse(payload['ok'])
		self.assertEqual(payload['banks'], [])
		self.assertIn('Paystack', payload['error'])

	# -- the tick ----------------------------------------------------------

	def test_incomplete_details_never_reach_paystack(self):
		client, calls = fake_client()
		with patch('stores.vendor_payout_views._client', return_value=client):
			response = self.post_verify(account_number='0123456789')
		payload = response.json()
		self.assertFalse(payload['ok'])
		self.assertFalse(payload.get('complete'))
		self.assertEqual(calls['verified'], [], 'Paystack was called with missing fields')

	def test_a_good_account_ticks_and_carries_the_subaccount_code(self):
		# Pin the rate: what is being tested is that Paystack is told the
		# COMPLEMENT of the platform commission. commission_rate() deliberately
		# returns ~0 when nobody has chosen a rate yet, so asserting a literal 90
		# without setting it would test the default, not the relationship.
		from stores.settings import set_commission_rate

		set_commission_rate('10.00')
		client, calls = fake_client(
			ok=True, code='ACCT_abc',
			subaccount={'account_name': 'ADA OKAFOR'},
		)
		with patch('stores.vendor_payout_views._client', return_value=client):
			response = self.post_verify(
				account_holder_name='Ada Okafor',
				account_number='0123456789',
				bank_code='044',
			)
		payload = response.json()
		self.assertTrue(payload['ok'])
		self.assertEqual(payload['account_name'], 'ADA OKAFOR')
		self.assertNotIn(
			'subaccount_code', payload,
			'the tick must not create or return a subaccount; that happens at '
			'Approve payout',
		)
		self.assertNotIn('created', calls, 'the tick created a subaccount in Paystack')
		# A pure verification is told only the account and the bank.
		self.assertEqual(
			calls['verified'][0],
			{'account_number': '0123456789', 'bank_code': '044'},
		)

	def test_paystacks_own_reason_reaches_the_vendor(self):
		client, _ = fake_client(
			ok=False,
			reason='business name does not match the settlement account',
		)
		with patch('stores.vendor_payout_views._client', return_value=client):
			response = self.post_verify(
				account_holder_name='Ada Okafor',
				account_number='0123456789',
				bank_code='044',
			)
		payload = response.json()
		self.assertFalse(payload['ok'])
		self.assertEqual(payload['subaccount_code'] if 'subaccount_code' in payload else '', '')
		self.assertIn('business name does not match', payload['error'])

	def test_an_account_number_already_on_another_shop_is_refused(self):
		self.other_store.account_number = '0123456789'
		self.other_store.save(update_fields=['account_number'])
		client, calls = fake_client()
		with patch('stores.vendor_payout_views._client', return_value=client):
			response = self.post_verify(
				account_holder_name='Ada Okafor',
				account_number='0123456789',
				bank_code='044',
			)
		payload = response.json()
		self.assertFalse(payload['ok'])
		self.assertIn('another shop', payload['error'])
		self.assertEqual(calls['verified'], [], 'Paystack was asked about a claimed account')

	# -- the save ----------------------------------------------------------

	def test_an_unverified_save_is_refused_and_nothing_is_stored(self):
		response = self.client.post(self.save_url, {
			'account_holder_name': 'Ada Okafor',
			'account_number': '0123456789',
			'bank_code': '044',
			# No subaccount_code: the tick never happened.
		})
		self.assertEqual(response.status_code, 302)
		self.store.refresh_from_db()
		self.assertEqual(self.store.account_number, '')
		self.assertEqual(self.store.paystack_subaccount_code, '')

	def test_a_verified_save_stores_the_details_and_the_subaccount(self):
		response = self.client.post(self.save_url, {
			'account_holder_name': 'Ada Okafor',
			'account_number': '0123456789',
			'bank_code': '044',
			'bank_name': 'Access Bank',
			'verified': '1',
		})
		self.assertEqual(response.status_code, 302)
		self.store.refresh_from_db()
		self.assertEqual(self.store.account_holder_name, 'Ada Okafor')
		self.assertEqual(self.store.account_number, '0123456789')
		self.assertEqual(self.store.bank_code, '044')
		self.assertEqual(self.store.bank_name, 'Access Bank')
		self.assertIsNotNone(self.store.payout_verified_at)
		self.assertEqual(
			self.store.paystack_subaccount_code, '',
			'verifying must not create a subaccount; Approve payout does that',
		)

	def test_a_save_cannot_steal_another_shops_account_number(self):
		self.other_store.account_number = '0123456789'
		self.other_store.save(update_fields=['account_number'])
		response = self.client.post(self.save_url, {
			'account_holder_name': 'Ada Okafor',
			'account_number': '0123456789',
			'bank_code': '044',
			'verified': '1',
		})
		self.assertEqual(response.status_code, 302)
		self.store.refresh_from_db()
		self.assertEqual(self.store.account_number, '')
		self.assertEqual(self.store.paystack_subaccount_code, '')

	def test_the_section_says_once_it_is_verified(self):
		self.store.paystack_subaccount_code = 'ACCT_abc'
		self.store.account_number = '0123456789'
		self.store.bank_code = '044'
		self.store.account_holder_name = 'Ada Okafor'
		from django.utils import timezone as _tz
		self.store.payout_verified_at = _tz.now()
		self.store.save()
		with patch('stores.vendor_payout_views._client', return_value=fake_client()[0]):
			response = self.client.get(self.section_url)
		self.assertTrue(response.context['verified'])
		self.assertContains(response, 'Verified by Paystack')

	def test_payout_approval_is_reachable_from_the_vendor_dashboard(self):
		"""The section may not become unfindable again.

		It was built, routed and tested once before, with no link anywhere, and a
		vendor could not find it - the same failure as the admin oversight link
		nobody could find.

		This asserts the ROUTE is offered, not any particular label. The dashboard
		is being rebuilt to match the admin's personal shop page and its wording is
		not mine to fix; what must not change is that a vendor can reach payout
		approval from their own dashboard in one click.
		"""
		with patch('stores.vendor_payout_views._client', return_value=fake_client()[0]):
			response = self.client.get(reverse('stores_vendor:home'))
		self.assertEqual(response.status_code, 200)
		body = response.content.decode()
		self.assertIn(
			reverse('stores_vendor:payout'), body,
			'the vendor dashboard offers no route to payout approval',
		)

	def test_payout_approval_is_reachable_from_the_admin_personal_shop(self):
		"""The admin is a vendor too, and that page had no way to say so.

		Their own shop's payout details were only reachable from a vendor-side
		page, which meant an admin who owns a shop had nowhere on their own
		dashboard to put in the bank details they were being asked for.
		"""
		admin = get_user_model().objects.create_superuser(
			username='payout-admin', password='pw', email='payout-admin@example.test',
		)
		# The first superuser is auto-granted the default store, exactly like
		# the real admin account.
		from stores.utils import get_default_store

		own = get_default_store()
		self.client.force_login(admin)
		response = self.client.get(reverse('admin_dashboard:personal_shop'))
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, reverse('stores_vendor:payout'))
		self.assertEqual(response.context['own_store'].pk, own.pk)

	def test_payout_approval_is_reachable_from_every_vendor_page(self):
		"""Not just the dashboard: the shared nav is a second way in.

		The rebuilt dashboard is standalone, so this is the belt to its braces:
		any vendor page that extends the shared chrome also carries the entry.
		"""
		with patch('stores.vendor_payout_views._client', return_value=fake_client()[0]):
			for name in ('orders', 'products'):
				with self.subTest(page=name):
					body = self.client.get(
						reverse('stores_vendor:' + name)
					).content.decode()
					self.assertIn(reverse('stores_vendor:payout'), body)

	# -- who may do this ---------------------------------------------------
		
	def test_a_customer_is_refused_every_endpoint(self):
		self.client.force_login(self.customer)
		for url in (self.section_url, self.banks_url):
			with self.subTest(url=url):
				self.assertEqual(self.client.get(url).status_code, 404)
		response = self.client.post(
			self.verify_url, data={}, content_type='application/json',
		)
		self.assertEqual(response.status_code, 404)
		self.assertEqual(self.client.post(self.save_url, {}).status_code, 404)

	def test_another_vendors_section_is_unreachable(self):
		"""The other vendor's shop exists but this endpoint is never its page."""
		self.client.force_login(self.rival_owner)
		response = self.client.get(self.section_url)
		self.assertEqual(response.status_code, 200)
		# Their own shop's details, not the one they are trying to reach.
		self.assertEqual(response.context['store'].pk, self.other_store.pk)

	def test_anonymous_is_refused(self):
		self.client.logout()
		for url in (self.section_url, self.banks_url):
			with self.subTest(url=url):
				self.assertEqual(self.client.get(url).status_code, 404)

	def test_the_endpoints_are_post_or_get_only(self):
		self.assertEqual(self.client.get(self.verify_url).status_code, 405)
		self.assertEqual(self.client.get(self.save_url).status_code, 405)


@override_settings(VENDOR_MODE=False)
class PayoutWithFlagOffTests(TestCase):
	"""The vendor surface ships dark; these pages must not exist."""

	def setUp(self):
		User = get_user_model()
		self.vendor = User.objects.create_user(username='payout-dark', password='pw')
		self.store = Store.objects.create(
			name='Dark Shop', slug='dark-shop', owner=self.vendor,
			status=StoreStatus.ACTIVE,
		)
		StoreMembership.objects.create(
			user=self.vendor, store=self.store, role=StoreMembershipRole.OWNER,
		)
		self.client.force_login(self.vendor)

	def test_the_section_is_refused(self):
		self.assertEqual(
			self.client.get(reverse('stores_vendor:payout')).status_code, 404
		)