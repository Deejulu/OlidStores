"""Wiring a vendor's payout: a Paystack subaccount and a split group.

Why this exists: under split rails the vendor's share settles to their own bank
account automatically and the platform's share comes back to David. Without it
every payment lands whole in the main account and no vendor is ever paid.

Two objects, one per vendor:

    subaccount   the vendor's settlement account on Paystack
    split group  a percentage split between that subaccount and the platform

The split is built PER VENDOR rather than once for the platform, because a
split group names the subaccounts it distributes to, and the platform is the
implicit bearer. One group per vendor keeps that explicit.

Commission is global and can be changed by David at any time, so the rate a
group was BUILT AT is recorded. A mismatch is what makes a split stale, and a
stale split is a silent under-payment, so it is detectable rather than assumed.
Refresh the groups whenever the rate changes.

Nothing here moves money and nothing is called unless SPLIT_ENABLED is on: the
whole path stays inert until P0-a has confirmed the semantics and the vendor
terms have been signed.
"""

import hashlib
import logging
from decimal import Decimal

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

from .models import (
	Store,
	StoreMembership,
	StoreMembershipRole,
	StoreStatus,
	StoreStatusEvent,
)
from .settings import (
	commission_rate as _commission_rate,
	rate_for as _store_rate,
)

logger = logging.getLogger(__name__)

#: Paystack rejects a percentage outside 0 < p < 100, so a 100% commission has
#: to be represented as a zero-share subaccount rather than a 100-share one.
#: This is the boundary P0-a answer (a) exists to settle, so it is asserted in
#: one place rather than assumed at each call site.
MIN_SHARE = Decimal('0.01')
MAX_SHARE = Decimal('99.99')


class PayoutSetupError(Exception):
	"""Paystack refused to set up this vendor's payout."""

	def __init__(self, message, raw=''):
		super().__init__(message)
		self.message = message
		self.raw = raw


#: Nigerian account numbers (Nubans) are 10 digits. Anything else cannot be a
#: valid settlement account, so it is rejected before Paystack is called.
NUBAN_LENGTH = 10

#: Cached Paystack bank list (code -> name) so a pre-flight can tell a known
#: settlement bank from a typo'd or unsupported code without a network call per
#: request. Falls back to an empty map if the list can't be loaded, in which
#: case the bank-code check is skipped rather than blocking on Paystack.
_BANK_CODE_CACHE_SECONDS = 60 * 60


def _known_bank_codes():
	"""Set of Paystack settlement-bank codes, cached."""
	cached = cache.get('payout_bank_codes')
	if cached is not None:
		return cached
	try:
		from paystack.client import PaystackClient
		from django.conf import settings as _settings
		client = PaystackClient(secret_key=_settings.PAYSTACK_SECRET)
		banks = client.list_banks()
		codes = {b.get('code') for b in banks if b.get('code')}
		cache.set('payout_bank_codes', codes, _BANK_CODE_CACHE_SECONDS)
		return codes
	except Exception:
		# Unknown bank list: skip the code check rather than block on Paystack.
		return None


def validate_payout_account(bank_code, account_number):
	"""Pre-flight a payout account before calling Paystack.

	Returns an error message, or None when the details pass the cheap local
	checks. This is NOT the authority on whether an account is real - only
	Paystack can confirm that - but it catches the gross mistakes (an unknown
	bank code, or an account number that is not a 10-digit Nuban) that would
	otherwise be sent to Paystack and rejected with a opaque "Account details
	are invalid".
	"""
	bank_code = (bank_code or '').strip()
	account_number = (account_number or '').strip()

	if not bank_code:
		return 'Please select a bank.'
	if not account_number:
		return 'Please enter your account number.'

	# Known bank code? (Skipped if the bank list can't be loaded.)
	codes = _known_bank_codes()
	if codes is not None and bank_code not in codes:
		return 'That bank is not recognised. Please choose it from the list.'

	# Nuban: 10 digits.
	if not (account_number.isdigit() and len(account_number) == NUBAN_LENGTH):
		return (
			'This account number does not look valid for the selected bank. '
			'Account numbers are 10 digits - please check it and try again.'
		)

	return None


def split_enabled():
	"""Whether payouts are wired at all.

	Read through django.conf.settings every call, so a test using
	override_settings takes effect immediately.
	"""
	return bool(getattr(settings, 'SPLIT_ENABLED', False))


def _client():
	from paystack.client import PaystackClient
	return PaystackClient(secret_key=settings.PAYSTACK_SECRET)


def vendor_share_percent(rate=None, store=None):
	"""The vendor's percentage of a sale, clamped to what Paystack accepts.

	This is a static fallback for places that do not know the order's goods
	and delivery breakdown. It is NOT used for checkout anymore: checkout
	builds a dynamic split so delivery is never commissioned.

	When `store` is given, that vendor's own commission override wins over the
	platform rate, so a shop billed at 7% pays 7% and not the platform default.
	"""
	if rate is None:
		rate = _store_rate(store) if store is not None else _commission_rate()
	rate = Decimal(rate)
	# An unset override means "use the platform default", never "charge nothing".
	if store is not None and getattr(store, 'commission_override', None) in (None, ''):
		rate = Decimal(_store_rate(store))
	share = Decimal('100') - rate
	# Paystack rejects shares of exactly 0 or 100: a 100% commission means the
	# vendor gets nothing (refuse via MIN_SHARE), a 0% commission means the
	# vendor gets everything (refuse via MAX_SHARE). Clamp both ends.
	share = max(MIN_SHARE, min(MAX_SHARE, share))
	return share


def checkout_split_percent(goods_total, delivery_fee, rate=None, store=None):
	"""The vendor's share percentage for one specific checkout.

	Delivery is never commissioned, so the vendor receives:

	    goods_total * (1 - rate) + delivery_fee

	as a percentage of the full charge. This is exact for this order, unlike
	the static `vendor_share_percent` which has to guess. When `store` is given
	the vendor's own commission override applies instead of the platform rate.
	"""
	rate = Decimal(rate if rate is not None else (_store_rate(store) if store is not None else _commission_rate()))
	total = Decimal(goods_total) + Decimal(delivery_fee)
	if total <= 0:
		return Decimal('0.00')
	vendor_share = (Decimal(goods_total) * (Decimal('100') - rate) / Decimal('100')) + Decimal(delivery_fee)
	share_pct = (vendor_share / total) * Decimal('100')
	return max(MIN_SHARE, min(MAX_SHARE, share_pct.quantize(Decimal('0.01'))))


def normalize_split_shares(shares):
	"""Round a list of share percentages and make them sum to exactly 100.00.

	Paystack rejects split groups whose subaccount shares don't total 100%.
	Each input share is rounded to 2dp independently, then the last share is
	adjusted by any remainder so the total is exactly 100.00. The platform
	absorbs the adjustment.

	Single-vendor splits are left alone: the platform is the implicit bearer
	and the vendor's share already reflects the exact goods + delivery split.
	"""
	if len(shares) <= 1:
		return [s.quantize(Decimal('0.01'), rounding='ROUND_HALF_UP') for s in shares]
	rounded = [s.quantize(Decimal('0.01'), rounding='ROUND_HALF_UP') for s in shares]
	total = sum(rounded, Decimal('0.00'))
	remainder = Decimal('100.00') - total
	adjusted_last = (rounded[-1] + remainder).quantize(Decimal('0.01'), rounding='ROUND_HALF_UP')
	rounded[-1] = max(MIN_SHARE, min(MAX_SHARE, adjusted_last))
	final_total = sum(rounded, Decimal('0.00'))
	if final_total != Decimal('100.00'):
		target = Decimal('100.00') / len(rounded)
		max_idx = max(range(len(rounded)), key=lambda i: abs(rounded[i] - target))
		rounded[max_idx] = (rounded[max_idx] + (Decimal('100.00') - final_total)).quantize(Decimal('0.01'), rounding='ROUND_HALF_UP')
	return rounded


def _basket_signature(store_ids, shares):
	"""A stable hash for a basket's vendor split, used as a cache key.

	Two identical baskets with the same vendors and rounded shares produce the
	same signature, so Paystack split groups can be reused instead of rebuilt
	every checkout.
	"""
	if not store_ids:
		return ''
	pairs = sorted(
		(str(store_id), Decimal(share).quantize(Decimal('0.01')))
		for store_id, share in zip(store_ids, shares)
	)
	raw = '|'.join(f'{store_id}:{share:.2f}' for store_id, share in pairs)
	return hashlib.sha256(raw.encode()).hexdigest()[:16]


def round_multi_vendor_shares(shares):
	"""Round vendor shares without taking the platform's remainder.

	Paystack's main account receives the percentage left after the listed
	subaccounts. Multi-vendor checkout must therefore preserve a total below
	100% when commission is due; only a rounding overflow is trimmed.
	"""
	rounded = [
		Decimal(share).quantize(Decimal('1'), rounding='ROUND_HALF_UP')
		for share in shares
	]
	if sum(rounded, Decimal('0')) <= Decimal('100'):
		return rounded

	excess = sum(rounded, Decimal('0')) - Decimal('100')
	for index in sorted(range(len(rounded)), key=lambda i: rounded[i], reverse=True):
		room = max(Decimal('0'), rounded[index] - Decimal('1'))
		adjustment = min(room, excess)
		rounded[index] -= adjustment
		excess -= adjustment
		if excess <= 0:
			break
	return rounded


def ensure_split_group_for_checkout(store, goods_total, delivery_fee, commission_rate=None):
	"""A per-checkout split group that excludes delivery from commission.

	Static split groups have to guess a single percentage for every possible
	order, which means delivery fees are commissioned by accident. This
	function builds a fresh group for this exact basket so the ledger and the
	payout agree: delivery stays platform-side, goods are commissioned at the
	recorded rate.

	The caller must NOT write the returned code back to
	`store.paystack_split_code`; that field is the per-store cached group
	only. Reusing it would make the cache believe a reusable group exists
	and skew the single-vendor path.
	"""
	if not split_enabled():
		return ''
	if store is None or store.status != StoreStatus.ACTIVE:
		return ''
	if not store.paystack_subaccount_code:
		return ''

	share = int(round(checkout_split_percent(
		goods_total, delivery_fee, store=store,
	)))  # vendor's share, integer for Paystack (e.g. 90)
	# Paystack rejects a share of 100, so a 0% commission must not create a
	# whole-charge group. Floor it at the smallest valid share.
	share = max(1, min(99, share))
	cache_key = f'paystack_split_{store.pk}_{goods_total}_{delivery_fee}_{share}'
	cached = cache.get(cache_key)
	if cached:
		return cached

	client = _client()
	try:
		response = client.create_split_group(
			group_name=f'{store.name} checkout {timezone.now().strftime("%Y%m%d-%H%M%S")}',
			group_type='percentage',
			currency='NGN',
			subaccounts=[{'subaccount': store.paystack_subaccount_code, 'share': share}],
			bearer_type='all-proportional',
		)
	except Exception as exc:
		logger.warning('checkout split group failed for store %s: %s', store.pk, exc)
		return ''
	code = (response or {}).get('data', {}).get('split_code') or (response or {}).get('split_code')
	if not code:
		return ''
	logger.info('checkout split %s built for store %s at %.2f%% (goods=%s delivery=%s)', code, store.pk, share, goods_total, delivery_fee)
	cache.set(cache_key, code, 3600)
	return code


def ensure_multi_vendor_split_group(vendor_splits):
	"""A split group for a multi-vendor checkout, cached by basket signature.

	`vendor_splits` is an iterable of (store, goods_total, delivery_fee) tuples.
	Each store's share is computed with `checkout_split_percent`. The platform's
	remaining percentage is deliberately left unassigned so it stays in the main
	Paystack account. The resulting split group is cached
	by a hash of the sorted vendor ids and rounded shares, so identical baskets
	reuse one group instead of hitting Paystack rate limits.
	"""
	if not split_enabled():
		return ''
	if not vendor_splits:
		return ''

	subaccounts = []
	shares = []
	store_ids = []
	for store, goods_total, delivery_fee in vendor_splits:
		if store.status != StoreStatus.ACTIVE:
			return ''
		if not store.paystack_subaccount_code:
			return ''
		share = int(round(checkout_split_percent(goods_total, delivery_fee, store=store)))
		shares.append(share)
		store_ids.append(store.pk)
		subaccounts.append({'subaccount': store.paystack_subaccount_code, 'share': float(share)})

	rounded = round_multi_vendor_shares(shares)
	for i, entry in enumerate(subaccounts):
		entry['share'] = float(rounded[i])

	signature = _basket_signature(store_ids, rounded)
	cache_key = f'paystack_split_multi_{signature}'
	cached = cache.get(cache_key)
	if cached:
		return cached

	client = _client()
	try:
		response = client.create_split_group(
			group_name=f'multi-vendor checkout {timezone.now().strftime("%Y%m%d-%H%M%S")}',
			group_type='percentage',
			currency='NGN',
			subaccounts=subaccounts,
			bearer_type='all-proportional',
		)
	except Exception as exc:
		logger.warning('multi-vendor split group failed: %s', exc)
		return ''
	code = (response or {}).get('data', {}).get('split_code') or (response or {}).get('split_code')
	if not code:
		return ''
	logger.info('multi-vendor split %s built for stores %s with shares %s', code, store_ids, rounded)
	cache.set(cache_key, code, 3600)
	return code


def is_split_stale(store):
	"""Whether the store's split group no longer matches the current rate.

	A stale split is the quiet failure in this whole feature: payments keep
	succeeding, the vendor keeps being paid, just the wrong amount, and nothing
	raises. Detecting it is the only reason the built-at rate is recorded.
	"""
	if not store.paystack_split_code:
		return False
	built_at = getattr(store, 'paystack_split_commission_rate', None)
	if built_at is None:
		return True
	return Decimal(built_at) != Decimal(_store_rate(store))


def ensure_owner_membership(store):
	"""Ensure the owner can access the shop while it is being reviewed.

	A vendor must be able to edit a draft/submitted shop and choose between
	 multiple shops before payout activation. Approval controls public listing
	 and checkout eligibility; membership controls the owner's dashboard access.
	"""
	membership, _ = StoreMembership.objects.get_or_create(
		user=store.owner,
		store=store,
		defaults={'role': StoreMembershipRole.OWNER},
	)
	return membership


@transaction.atomic
def ensure_subaccount(store, client=None):
	"""Return the vendor's Paystack subaccount code, creating it if needed.

	Idempotent: a store that already has a code is not re-created, so this is
	safe to call on every activation attempt.
	"""
	if not split_enabled():
		return store.paystack_subaccount_code

	if store.paystack_subaccount_code:
		# If the recorded subaccount no longer exists or is inactive on
		# Paystack's side, drop it and create a fresh one. Use the injected
		# client so callers can test the whole path without a network, but do
		# not create a second account when the call could not be verified.
		check_client = client or _client()
		try:
			result = check_client.get_subaccount(store.paystack_subaccount_code)
			if not result or not result.get('active', False):
				store.paystack_subaccount_code = ''
				store.save(update_fields=['paystack_subaccount_code', 'updated_at'])
		except Exception:
			# Unknown state must not silently spin up a duplicate account.
			logger.warning(
				'could not verify subaccount %s for store %s; keeping it: %s',
				store.paystack_subaccount_code, store.pk, 'unverified',
			)

	if store.paystack_subaccount_code:
		return store.paystack_subaccount_code

	missing = [
		name for name, value in (
			('bank_name', store.bank_name),
			('bank_code', store.bank_code),
			('account_number', store.account_number),
			('account_holder_name', store.account_holder_name),
		) if not value
	]
	if missing:
		raise PayoutSetupError(
			'Bank details are incomplete: ' + ', '.join(missing) + '.'
		)

	client = client or _client()
	try:
		response = client.create_subaccount(
			business_name=store.name,
			settlement_bank=store.bank_code,
			account_number=store.account_number,
			# The vendor's own rate, not the platform default: a shop billed at
			# 7% must be created with a 7% charge rather than a 10% one.
			percentage_charge=_store_rate(store),
			email=store.contact_email or store.owner.email,
		)
	except Exception as exc:
		raise PayoutSetupError(str(exc), raw=str(exc)) from exc

	data = (response or {}).get('data') or {}
	code = data.get('subaccount_code') or (response or {}).get('subaccount_code')
	if not code:
		raise PayoutSetupError(
			'Paystack accepted the request but returned no subaccount code.',
			raw=str(response),
		)

	store.paystack_subaccount_code = code
	store.payout_verified_at = __import__('django.utils.timezone', fromlist=['now']).now()
	store.payout_verification_error = ''
	store.save(update_fields=[
		'paystack_subaccount_code', 'payout_verified_at',
		'payout_verification_error', 'updated_at',
	])
	logger.info('subaccount %s created for store %s', code, store.pk)
	return code


@transaction.atomic
def ensure_split_group(store, client=None):
	"""Return the vendor's split code, creating or refreshing the group if needed.

	Refreshed when that vendor's commission rate has moved since the group was built,
	because Paystack applies the split's own shares at charge time and will not
	notice that the vendor's rate changed.
	"""
	if not split_enabled():
		return store.paystack_split_code

	subaccount_code = ensure_subaccount(store, client=client)
	if not subaccount_code:
		raise PayoutSetupError('No subaccount for this store yet.')

	rate = _store_rate(store)
	share = vendor_share_percent(rate)
	if store.paystack_split_code and not is_split_stale(store):
		return store.paystack_split_code

	client = client or _client()
	try:
		response = client.create_split(
			split_code='',
			split_type='percentage',
			currency='NGN',
			subaccounts=[{'subaccount': subaccount_code, 'share': int(round(share))}],
			bearer_type='all-proportional',
			name=f'{store.name} ({store.slug})',
		)
	except Exception as exc:
		raise PayoutSetupError(str(exc), raw=str(exc)) from exc

	data = (response or {}).get('data', {}) or (response or {})
	code = data.get('split_code')
	if not code:
		raise PayoutSetupError(
			'Paystack accepted the request but returned no split code.',
			raw=str(response),
		)

	store.paystack_split_code = code
	store.paystack_split_commission_rate = rate
	store.save(update_fields=[
		'paystack_split_code', 'paystack_split_commission_rate', 'updated_at',
	])
	logger.info('split %s built for store %s at %.2f%% vendor share', code, store.pk, share)
	return code


def setup_payout(store, client=None):
	"""Wire a store's payout end to end, recording the outcome either way.

	On failure the store is moved to verification_failed with the reason kept, so
	the vendor and the operator can both see what Paystack objected to. The
	reason is not swallowed: a payout that silently failed leaves a live shop
	whose money goes entirely to the platform.
	"""
	if not split_enabled():
		# Refuse rather than no-op. The admin action would otherwise report
		# success for a payout that was never wired, which is the quiet failure
		# this whole module exists to prevent.
		raise PayoutSetupError(
			'Payouts are not wired (SPLIT_ENABLED is off). '
			'Nothing was sent to Paystack.'
		)

	# Pre-flight: catch a bank code / account-number mismatch before paying
	# Paystack, so the operator gets a clear message instead of an opaque
	# "Account details are invalid" from the subaccount call.
	preflight = validate_payout_account(store.bank_code, store.account_number)
	if preflight:
		raise PayoutSetupError(preflight)

	try:
		subaccount = ensure_subaccount(store, client=client)
		split_code = ensure_split_group(store, client=client)
	except PayoutSetupError as exc:
		previous = store.status
		store.status = StoreStatus.VERIFICATION_FAILED
		store.payout_verification_error = exc.message
		store.save(update_fields=['status', 'payout_verification_error', 'updated_at'])
		StoreStatusEvent.objects.create(
			store=store, from_status=previous, to_status=store.status,
			note=f'payout setup failed: {exc.message}',
		)
		logger.warning('payout setup failed for store %s: %s (raw: %s)', store.pk, exc.message, getattr(exc, 'raw', ''))
		raise

	if store.status in (StoreStatus.APPROVED, StoreStatus.PAYOUT_SETUP_PENDING, StoreStatus.VERIFICATION_FAILED):
		previous = store.status
		store.status = StoreStatus.ACTIVE
		store.payout_verification_error = ''
		store.save(update_fields=['status', 'payout_verification_error', 'updated_at'])
		StoreStatusEvent.objects.create(
			store=store, from_status=previous, to_status=store.status,
			note='payout verified, shop is now public',
		)

	ensure_owner_membership(store)
	try:
		from .directory_views import invalidate_directory_cache
		invalidate_directory_cache()
	except Exception:
		import logging
		logging.getLogger(__name__).warning('Directory cache invalidation failed: shop_id=%s', store.pk)
	return {'subaccount_code': subaccount, 'split_code': split_code}


def split_code_for_checkout(store, goods_total=None, delivery_fee=None):
	"""The split code the checkout page should charge with, or ''.

	Returns '' unless payouts are enabled, the store has a group, the group is
	not stale, and the shop is active. A stale group is refused rather than
	charged with, because charging with it would quietly pay the vendor the old
	rate.

	When `goods_total` and `delivery_fee` are provided, a dynamic per-checkout
	split group is built that excludes delivery from commission. The caller
	must NOT write the returned code back to `store.paystack_split_code`.
	"""
	if store is None or not split_enabled():
		return ''
	if store.status != StoreStatus.ACTIVE:
		return ''
	if goods_total is not None or delivery_fee is not None:
		return ensure_split_group_for_checkout(store, goods_total, delivery_fee)
	if not store.paystack_split_code:
		return ''
	if is_split_stale(store):
		logger.warning(
			'store %s has a stale split group; checkout will not split', store.pk
		)
		return ''
	return store.paystack_split_code


def stores_with_stale_splits():
	"""Every store whose split no longer matches the current commission rate."""
	return [
		store for store in Store.objects.exclude(paystack_split_code='')
		if is_split_stale(store)
	]
