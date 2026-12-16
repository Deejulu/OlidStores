"""Tests for vendor payout wiring: subaccount, split group, and checkout.

The Paystack client is always mocked. Nothing here touches the network, and the
whole path is inert while SPLIT_ENABLED is off — which is the state the site
ships in, and the state these tests must be able to assert.

The load-bearing cases are the quiet failures: a stale split group pays the
vendor the OLD rate without raising anything, and an unverified shop has
nowhere to send money. Both are covered explicitly.
"""

from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from orders.models import Cart
from products.models import Category, Product
from stores.models import Store, StoreMembership, StoreMembershipRole, StoreStatus
from stores.payouts import (
    MAX_SHARE,
    MIN_SHARE,
    PayoutSetupError,
    ensure_split_group,
    ensure_split_group_for_checkout,
    ensure_subaccount,
    is_split_stale,
    normalize_split_shares,
    setup_payout,
    split_code_for_checkout,
    stores_with_stale_splits,
    vendor_share_percent,
)
from stores.settings import set_commission_rate


class FakePaystackClient:
	"""Enough of the real client to exercise the wiring, and nothing more."""

	def __init__(self, subaccount_code='ACCT_vendor', split_code='SPLIT_vendor'):
		self.subaccount_code = subaccount_code
		self.split_code = split_code
		self.subaccount_calls = []
		self.split_calls = []
		self.subaccount_error = None
		self.split_error = None
		self.subaccount_response = None
		self.split_response = None

	def create_subaccount(self, **kwargs):
		self.subaccount_calls.append(kwargs)
		if self.subaccount_error:
			raise self.subaccount_error
		if self.subaccount_response is not None:
			return self.subaccount_response
		return {'status': True, 'data': {
			'subaccount_code': self.subaccount_code,
			'active': True,
			'settlement_bank': kwargs.get('settlement_bank'),
			'percentage_charge': kwargs.get('percentage_charge'),
		}}

	def create_split(self, **kwargs):
		self.split_calls.append(kwargs)
		if self.split_error:
			raise self.split_error
		if self.split_response is not None:
			return self.split_response
		return {'status': True, 'data': {
			'split_code': self.split_code,
			'bearer_type': kwargs.get('bearer_type'),
		}}

	def create_split_group(self, **kwargs):
		self.split_calls.append(kwargs)
		if self.split_error:
			raise self.split_error
		if self.split_response is not None:
			return self.split_response
		return {'status': True, 'data': {
			'split_code': self.split_code,
			'bearer_type': kwargs.get('bearer_type'),
		}}


class PayoutTestCase(TestCase):
	def setUp(self):
		User = get_user_model()
		self.owner = User.objects.create_user(
			username='payvendor', password='pw', email='pay@vendor.example',
		)
		self.store = Store.objects.create(
			name='Payout Shop', slug='payout-shop', owner=self.owner,
			status=StoreStatus.PAYOUT_SETUP_PENDING,
			bank_name='Test Bank', bank_code='058',
			account_number='0123456789', account_holder_name='Payout Vendor',
			contact_email='payouts@vendor.example',
		)
		set_commission_rate('10.00')

	def banked(self, **overrides):
		for name, value in overrides.items():
			setattr(self.store, name, value)
		self.store.save()
		return self.store


@override_settings(SPLIT_ENABLED=False)
class SplitDisabledTests(PayoutTestCase):
	"""The shipped state: payouts are off and nothing reaches Paystack."""

	def test_the_client_is_never_called(self):
		client = FakePaystackClient()
		self.assertEqual(ensure_subaccount(self.store, client=client), '')
		self.assertEqual(ensure_split_group(self.store, client=client), '')
		self.assertEqual(client.subaccount_calls, [])
		self.assertEqual(client.split_calls, [])

	def test_checkout_never_carries_a_split_code(self):
		self.banked(
			paystack_split_code='SPLIT_x', paystack_subaccount_code='ACCT_x',
			status=StoreStatus.ACTIVE,
		)
		self.assertEqual(split_code_for_checkout(self.store), '')

	def test_a_shop_is_not_activated_by_payout_setup(self):
		"""Off means off, even for a shop in payout setup."""
		with self.assertRaises(PayoutSetupError):
			setup_payout(self.store, client=FakePaystackClient())


@override_settings(SPLIT_ENABLED=True)
class SubaccountTests(PayoutTestCase):
	def test_the_bank_details_are_sent_to_paystack(self):
		client = FakePaystackClient()
		code = ensure_subaccount(self.store, client=client)
		self.assertEqual(code, 'ACCT_vendor')
		sent = client.subaccount_calls[0]
		self.assertEqual(sent['business_name'], 'Payout Shop')
		self.assertEqual(sent['settlement_bank'], '058')
		self.assertEqual(sent['account_number'], '0123456789')
		self.assertEqual(sent['percentage_charge'], Decimal('10.00'))

	def test_the_code_is_persisted(self):
		ensure_subaccount(self.store, client=FakePaystackClient())
		self.store.refresh_from_db()
		self.assertEqual(self.store.paystack_subaccount_code, 'ACCT_vendor')
		self.assertIsNotNone(self.store.payout_verified_at)

	def test_it_is_idempotent(self):
		client = FakePaystackClient()
		ensure_subaccount(self.store, client=client)
		ensure_subaccount(self.store, client=client)
		self.assertEqual(len(client.subaccount_calls), 1, 'subaccount created twice')

	def test_incomplete_bank_details_are_refused_before_calling_paystack(self):
		self.banked(account_number='')
		client = FakePaystackClient()
		with self.assertRaises(PayoutSetupError) as caught:
			ensure_subaccount(self.store, client=client)
		self.assertIn('account_number', caught.exception.message)
		self.assertEqual(client.subaccount_calls, [])

	def test_a_paystack_refusal_surfaces_the_reason(self):
		client = FakePaystackClient()
		client.subaccount_error = RuntimeError('Account details are invalid')
		with self.assertRaises(PayoutSetupError) as caught:
			ensure_subaccount(self.store, client=client)
		self.assertIn('Account details are invalid', caught.exception.message)

	def test_a_response_without_a_code_is_treated_as_a_failure(self):
		client = FakePaystackClient()
		client.subaccount_response = {'status': True, 'data': {}}
		with self.assertRaises(PayoutSetupError) as caught:
			ensure_subaccount(self.store, client=client)
		self.assertIn('no subaccount code', caught.exception.message)


@override_settings(SPLIT_ENABLED=True)
class SplitGroupTests(PayoutTestCase):
	def test_the_vendor_share_is_the_complement_of_the_commission(self):
		self.assertEqual(vendor_share_percent(Decimal('10')), Decimal('90.00'))
		self.assertEqual(vendor_share_percent(Decimal('2.5')), Decimal('97.50'))
		self.assertEqual(vendor_share_percent(Decimal('20')), Decimal('80.00'))

	def test_the_share_is_clamped_to_what_paystack_accepts(self):
		"""Paystack rejects 0 and 100, so the boundary is handled once, here.

		At a 0% commission the vendor would take 100%, which Paystack will not
		accept; at a 100% commission they would take 0%, also refused. Both ends
		land on the nearest share Paystack allows rather than failing at charge
		time.
		"""
		self.assertEqual(vendor_share_percent(Decimal('100')), MIN_SHARE)
		self.assertEqual(vendor_share_percent(Decimal('0')), MAX_SHARE)
		self.assertLess(MIN_SHARE, Decimal('1'))
		self.assertGreater(MAX_SHARE, Decimal('99'))

	def test_the_group_carries_the_vendor_subaccount_and_the_platform_bears(self):
		client = FakePaystackClient()
		code = ensure_split_group(self.store, client=client)
		self.assertEqual(code, 'SPLIT_vendor')
		sent = client.split_calls[0]
		self.assertEqual(
			sent['subaccounts'],
			[{'subaccount': 'ACCT_vendor', 'share': 90}],
		)
		self.assertEqual(sent['bearer_type'], 'all-proportional')

	def test_the_rate_it_was_built_at_is_recorded(self):
		ensure_split_group(self.store, client=FakePaystackClient())
		self.store.refresh_from_db()
		self.assertEqual(self.store.paystack_split_commission_rate, Decimal('10.00'))
		self.assertFalse(is_split_stale(self.store))

	def test_a_second_call_does_not_rebuild(self):
		client = FakePaystackClient()
		ensure_split_group(self.store, client=client)
		ensure_split_group(self.store, client=client)
		self.assertEqual(len(client.split_calls), 1)

	def test_a_commission_change_makes_the_split_stale_and_it_is_rebuilt(self):
		client = FakePaystackClient()
		ensure_split_group(self.store, client=client)
		self.assertFalse(is_split_stale(self.store))

		set_commission_rate('15.00')
		self.store.refresh_from_db()
		self.assertTrue(is_split_stale(self.store), 'a rate change must be detected')
		self.assertIn(self.store, stores_with_stale_splits())

		ensure_split_group(self.store, client=client)
		self.store.refresh_from_db()
		self.assertFalse(is_split_stale(self.store))
		self.assertEqual(len(client.split_calls), 2, 'stale group was not rebuilt')
		self.assertEqual(client.split_calls[1]['subaccounts'][0]['share'], 85)

	def test_a_stale_split_is_refused_at_checkout(self):
		"""Charging with it would quietly pay the vendor the old share."""
		ensure_split_group(self.store, client=FakePaystackClient())
		self.banked(status=StoreStatus.ACTIVE)
		self.assertEqual(split_code_for_checkout(self.store), 'SPLIT_vendor')

		set_commission_rate('15.00')
		self.store.refresh_from_db()
		self.assertEqual(
			split_code_for_checkout(self.store), '',
			'a stale split must not be sent to Paystack',
		)


@override_settings(SPLIT_ENABLED=True)
class SetupPayoutTests(PayoutTestCase):
	def test_success_activates_the_shop(self):
		result = setup_payout(self.store, client=FakePaystackClient())
		self.store.refresh_from_db()
		self.assertEqual(result['split_code'], 'SPLIT_vendor')
		self.assertEqual(self.store.status, StoreStatus.ACTIVE)

	def test_success_grants_the_owner_vendor_dashboard_membership(self):
		setup_payout(self.store, client=FakePaystackClient())
		self.assertTrue(
			StoreMembership.objects.filter(
				user=self.owner,
				store=self.store,
				role=StoreMembershipRole.OWNER,
			).exists()
		)

	def test_failure_marks_the_shop_and_keeps_the_reason(self):
		client = FakePaystackClient()
		client.subaccount_error = RuntimeError('Account details are invalid')
		with self.assertRaises(PayoutSetupError):
			setup_payout(self.store, client=client)
		self.store.refresh_from_db()
		self.assertEqual(self.store.status, StoreStatus.VERIFICATION_FAILED)
		self.assertIn('Account details are invalid', self.store.payout_verification_error)

	def test_a_failed_shop_is_never_public(self):
		"""The quiet failure: a live shop with nowhere to send the share."""
		client = FakePaystackClient()
		client.subaccount_error = RuntimeError('nope')
		with self.assertRaises(PayoutSetupError):
			setup_payout(self.store, client=client)
		self.store.refresh_from_db()
		self.assertNotEqual(self.store.status, StoreStatus.ACTIVE)
		self.assertEqual(split_code_for_checkout(self.store), '')

	def test_the_outcome_is_recorded_in_the_status_history(self):
		client = FakePaystackClient()
		client.split_error = RuntimeError('split refused')
		with self.assertRaises(PayoutSetupError):
			setup_payout(self.store, client=client)
		notes = list(self.store.status_events.values_list('note', flat=True))
		self.assertTrue(any('payout setup failed' in note for note in notes))


@override_settings(SPLIT_ENABLED=True)
class CheckoutCarriesTheSplitTests(TestCase):
	"""The split code must actually reach Paystack, which initialises in JS."""

	def setUp(self):
		User = get_user_model()
		self.owner = User.objects.create_user(username='coowner', password='pw')
		self.customer = User.objects.create_user(username='cocustomer', password='pw')
		self.store = Store.objects.create(
			name='Checkout Split Shop', slug='checkout-split-shop', owner=self.owner,
			status=StoreStatus.ACTIVE, bank_name='B', bank_code='058',
			account_number='0123456789', account_holder_name='O',
		)
		StoreMembership.objects.create(
			user=self.owner, store=self.store, role=StoreMembershipRole.OWNER,
		)
		category = Category.objects.create(store=self.store, name='Split')
		self.product = Product.objects.create(
			store=self.store, name='Split Widget', price=Decimal('10000.00'),
			description='d', category=category, stock=5, size='medium',
		)
		set_commission_rate('10.00')
		self.client.force_login(self.customer)

	def test_the_checkout_page_exposes_the_split_code(self):
		self.store.paystack_split_code = 'SPLIT_checkout'
		self.store.paystack_subaccount_code = 'ACCT_checkout'
		self.store.paystack_split_commission_rate = Decimal('10.00')
		self.store.save()

		self.client.post(reverse('orders:add_to_cart'), {
			'product_id': self.product.pk, 'quantity': '1',
		})
		with mock.patch('orders.views.ensure_split_group_for_checkout', return_value='SPLIT_checkout'):
			response = self.client.get(reverse('orders:checkout'))
		self.assertEqual(response.status_code, 200)
		self.assertIn("splitCode: 'SPLIT_checkout'", response.content.decode())

	def test_the_page_carries_an_empty_split_code_when_payouts_are_off(self):
		with override_settings(SPLIT_ENABLED=False):
			response = self.client.get(reverse('orders:checkout'))
		self.assertIn("splitCode: ''", response.content.decode())

	def test_the_transaction_records_the_split_it_was_charged_under(self):
		"""So a payment can be traced to the subaccount it settled through."""
		from decimal import Decimal as D

		from orders.models import Cart, CartItem, PaymentTransaction
		from orders.services import place_order_group

		cart = Cart.objects.create(user=self.customer, store=self.store)
		line = CartItem.objects.create(
			cart=cart, product=self.product, quantity=1, price=D('10000.00'),
		)
		place_order_group(
			items=[line], payment_method='paystack', status='Processing',
			user=self.customer, store=self.store, full_name='Buyer', phone='0',
			delivery_address='a', payment_reference='SPLIT-REF-1',
			payment_amount=D('10000.00'), split_code='SPLIT_checkout',
			cart=cart,
		)
		record = PaymentTransaction.objects.get(reference='SPLIT-REF-1')
		self.assertEqual(record.split_code, 'SPLIT_checkout')
		self.assertEqual(record.store_id, self.store.pk)

	def test_dynamic_split_excludes_delivery_from_commission(self):
		"""The vendor's share percentage is computed from goods + delivery."""
		self.store.paystack_split_code = 'SPLIT_stale'
		self.store.paystack_subaccount_code = 'ACCT_checkout'
		self.store.paystack_split_commission_rate = Decimal('10.00')
		self.store.save()

		client = FakePaystackClient()
		with mock.patch('stores.payouts._client', return_value=client):
			split = ensure_split_group_for_checkout(
				self.store,
				goods_total=Decimal('10000.00'),
				delivery_fee=Decimal('2000.00'),
			)
		self.assertTrue(split.startswith('SPLIT_'))
		self.assertEqual(len(client.split_calls), 1)
		subaccounts = client.split_calls[0]['subaccounts']
		self.assertEqual(len(subaccounts), 1)
		self.assertEqual(subaccounts[0]['subaccount'], 'ACCT_checkout')
		expected_share = (
			(Decimal('10000.00') * Decimal('0.90')) + Decimal('2000.00')
		) / Decimal('12000.00') * Decimal('100')
		# Paystack requires integer share values, so the dynamic split sends
		# the rounded integer (92), not the exact percentage (91.67).
		self.assertEqual(subaccounts[0]['share'], int(round(expected_share)))

	def test_checkout_uses_dynamic_split_with_goods_and_delivery(self):
		"""The checkout view passes the exact basket to the dynamic split."""
		self.store.paystack_split_code = 'SPLIT_stale'
		self.store.paystack_subaccount_code = 'ACCT_checkout'
		self.store.paystack_split_commission_rate = Decimal('10.00')
		self.store.save()

		self.client.post(reverse('orders:add_to_cart'), {
			'product_id': self.product.pk, 'quantity': '1',
		})

		from delivery.services import calculate
		cart = Cart.objects.get(user=self.customer)
		quote = calculate(cart.items.all(), 'Delta', 'Warri South', '')
		delivery_fee = quote.amount or Decimal('0.00')
		goods_total = Decimal('10000.00')
		expected_total = goods_total + delivery_fee
		expected_kobo = int(round(float(expected_total) * 100))

		with mock.patch('orders.views.ensure_split_group_for_checkout', return_value='SPLIT_dynamic') as mock_split, \
			 mock.patch('orders.views._verify_paystack_reference', return_value={
				 'status': True,
				 'data': {
					 'status': 'success',
					 'amount': expected_kobo,
					 'currency': 'NGN',
					 'reference': 'test-ref-dynamic',
				 },
			 }):
			response = self.client.post(reverse('orders:checkout'), {
				'payment_method': 'paystack',
				'paystack_reference': 'test-ref-dynamic',
				'full_name': 'Test Buyer',
				'phone': '08000000000',
				'email': 'test@example.com',
				'delivery_address': '123 Test Street',
				'delivery_state': 'Delta',
				'delivery_lga': 'Warri South',
			})

		self.assertEqual(response.status_code, 302)
		self.assertEqual(mock_split.call_count, 1)
		call_args = mock_split.call_args
		self.assertEqual(call_args[0][0], self.store)
		self.assertEqual(call_args[0][1], goods_total)
		self.assertEqual(call_args[0][2], delivery_fee)


class NormalizeSplitSharesTests(TestCase):
    """Stage 0e: rounding remainder so shares always sum to exactly 100%."""

    def test_three_vendors_awkward_amount_sums_to_exactly_100(self):
        shares = normalize_split_shares([
            Decimal('33.333'),
            Decimal('33.333'),
            Decimal('33.334'),
        ])
        self.assertEqual(sum(shares), Decimal('100.00'))
        self.assertEqual(len(shares), 3)

    def test_two_vendors_rounding_up_sums_to_exactly_100(self):
        shares = normalize_split_shares([
            Decimal('50.005'),
            Decimal('49.995'),
        ])
        self.assertEqual(sum(shares), Decimal('100.00'))
        self.assertEqual(len(shares), 2)

    def test_single_vendor_is_unchanged(self):
        shares = normalize_split_shares([Decimal('90.00')])
        self.assertEqual(shares, [Decimal('90.00')])

    def test_empty_list_returns_empty(self):
        self.assertEqual(normalize_split_shares([]), [])