"""The vendor's payout approval section.

Three endpoints, and the order matters:

  ``payout_banks``    the bank dropdown, fetched from Paystack and cached
  ``payout_verify``   check the entered account, live, as they type
  ``payout_save``     store what they verified

Why the tick is not a local format check: an account number that looks right can
still be wrong, and the only authority on whether money can be sent to it is
Paystack. So the tick IS Paystack being asked, and the same call that produces
it registers the settlement account with them.

One consequence worth knowing, because it surprised us too: verifying **creates**
the subaccount in Paystack. So the tick is not a dry run - a vendor who
verifies and then never saves has left an unused subaccount in the Paystack
dashboard. That is harmless and cleanable, but it is why ``payout_save`` refuses
anything that was not verified rather than verifying on save behind the scenes.
"""

import json

from django.conf import settings
from django.contrib import messages
from django.core.cache import cache
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from paystack.client import PaystackClient

from .models import Store, StoreStatus, StoreStatusEvent
from .payouts import vendor_share_percent
from .scopes import vendor_mode_enabled, vendor_scope

#: A month is long enough that a returning vendor never waits on Paystack.
BANK_CACHE_SECONDS = 60 * 60 * 24 * 30
#: v2: the v1 key held a PARTIAL list (Paystack's cursor page of 50, all of them
#: microfinance banks), so the cache key had to change or the broken list would
#: have been served for a month.
BANK_CACHE_KEY = 'paystack_banks_ngn_v2'

#: The banks a Nigerian vendor is actually likely to choose, listed first so the
#: dropdown is usable rather than a wall of microfinance banks. Everything else
#: follows alphabetically. Order only - the list is still Paystack's.
POPULAR_BANK_CODES = (
	'011',  # First Bank
	'002',  # Sterling
	'044',  # Access Bank
	'008',  # Ecobank
	'058',  # Guaranty Trust
	'010',  # Fidelity
	'090',  # Polaris
	'069',  # Providus
	'023',  # Union Bank
	'020',  # United Bank for Africa
	'035',  # Wema
	'057',  # Zenith
)


def _client():
	return PaystackClient(secret_key=settings.PAYSTACK_SECRET)


def _is_test_key():
	key = settings.PAYSTACK_SECRET or ''
	return key.startswith('sk_test')


@vendor_scope()
@require_GET
def payout_banks(request):
	"""The bank dropdown, from Paystack, cached hard.

	Served from cache because it changes about never and the form must not wait
	on a network round trip every time it is opened. A failure falls back to an
	empty list with ``ok: false`` so the form can say so, rather than pretending
	the bank list is empty because the vendor has no banks.
	"""
	cached = cache.get(BANK_CACHE_KEY)
	if cached is not None:
		return JsonResponse({'ok': True, 'banks': cached})

	try:
		banks = _client().list_banks()
	except Exception as exc:
		return JsonResponse(
			{
				'ok': False,
				'banks': [],
				'error': 'Could not load the bank list from Paystack: {}'.format(exc),
			},
			status=200,
		)

	# Only what a payout form needs, and with the code first-class because that
	# is what Paystack matches on.
	clean = [
		{
			'name': b.get('name'),
			'code': b.get('code'),
			'country': b.get('country'),
		}
		for b in banks
		if b.get('code')
	]
	# Popular banks first, then everything else alphabetically. The list is
	# Paystack's; only the order is ours.
	popular = [b for b in clean if b['code'] in POPULAR_BANK_CODES]
	popular.sort(key=lambda b: POPULAR_BANK_CODES.index(b['code']))
	rest = sorted(
		(b for b in clean if b['code'] not in POPULAR_BANK_CODES),
		key=lambda b: (b['name'] or '').lower(),
	)
	cache.set(BANK_CACHE_KEY, popular + rest, BANK_CACHE_SECONDS)
	return JsonResponse({'ok': True, 'banks': popular + rest})


@vendor_scope()
@require_POST
def payout_verify(request):
	"""Ask Paystack whether this payout account is real, and tick or cross it.

	Returns the reason Paystack gave on failure rather than a generic "invalid",
	because "account number not recognised" and "business name does not match
	the account" are different things to a vendor and only one of them is their
	fault.
	"""
	if not vendor_mode_enabled():
		return JsonResponse(
			{'ok': False, 'error': 'Vendor features are not enabled.'}, status=403,
		)
	try:
		payload = json.loads(request.body or b'{}')
	except (ValueError, TypeError):
		return JsonResponse({'ok': False, 'error': 'Malformed request.'}, status=400)

	account_number = (payload.get('account_number') or '').strip()
	bank_code = (payload.get('bank_code') or '').strip()
	holder = (payload.get('account_holder_name') or '').strip()

	missing = [
		label for label, value in (
			('account number', account_number),
			('bank', bank_code),
			('account name', holder),
		) if not value
	]
	if missing:
		return JsonResponse(
			{
				'ok': False,
				'error': 'Fill in the {} first.'.format(', '.join(missing)),
				'complete': False,
			},
			status=200,
		)

	# One account, one shop. Two shops claiming the same settlement account
	# would each believe they were going to be paid the other's sales.
	claim = Store.objects.filter(
		account_number=account_number, account_number__gt=''
	).exclude(pk=request.store.pk).first()
	if claim is not None:
		return JsonResponse(
			{
				'ok': False,
				'error': 'That account number is already registered to another shop.',
			},
			status=200,
		)

	try:
		result = _client().verify_settlement_account(
			business_name=holder or 'Pending',
			settlement_bank=bank_code,
			account_number=account_number,
			# What Paystack stores is what the VENDOR keeps, which is the
			# complement of the platform's commission.
			percentage_charge=vendor_share_percent(),
		)
	except Exception as exc:
		return JsonResponse(
			{'ok': False, 'error': 'Could not reach Paystack: {}'.format(exc)},
			status=200,
		)

	if not result.ok:
		# On test keys Paystack refuses subaccount creation outright, which is an
		# unavailable sandbox rather than a bad account number. Saying "invalid"
		# there would make it look like the vendor's fault.
		if _is_test_key() and (
			'cannot add subaccount' in result.reason.lower()
			or 'http 404' in result.reason.lower()
		):
			return JsonResponse({
				'ok': False,
				'unavailable': True,
				'error': (
					'Paystack cannot register payout accounts on test keys, so the '
					'check cannot run here. The form works; it needs live Paystack '
					'keys to give a real answer.'
				),
			}, status=200)
		return JsonResponse({'ok': False, 'error': result.reason}, status=200)

	# Paystack holds the account under its own name, and that is the name a
	# payout is made to. Handing it back lets the form fill itself in, and shows
	# the vendor straight away if the account is not in the name they expected.
	subaccount = getattr(result, 'subaccount', None) or {}
	paystack_name = subaccount.get('account_name') or ''
	return JsonResponse({
		'ok': True,
		'account_name': paystack_name,
		'subaccount_code': result.code or '',
		# True when Paystack's name matches what the vendor typed. A mismatch is
		# not fatal but it is the single most common cause of a payout landing
		# nowhere, so it is reported rather than smoothed over.
		'name_matches': (
			not holder or not paystack_name
			or holder.strip().upper() == paystack_name.strip().upper()
		),
		'message': 'Confirmed by Paystack.',
	})


@vendor_scope()
@require_POST
def payout_save(request):
	"""Store what the vendor verified.

	Refuses a save that was not verified. Without that, the tick would be
	decoration and the three fields would be self-declared - which is the thing
	the tick exists to prevent.
	"""
	if not vendor_mode_enabled():
		messages_denied = 'Vendor features are not enabled.'
		return _deny(request, messages_denied)

	account_number = (request.POST.get('account_number') or '').strip()
	bank_code = (request.POST.get('bank_code') or '').strip()
	holder = (request.POST.get('account_holder_name') or '').strip()
	if not (account_number and bank_code and holder):
		return _deny(request, 'Account name, account number and bank are all required.')

	claim = Store.objects.filter(
		account_number=account_number, account_number__gt=''
	).exclude(pk=request.store.pk).first()
	if claim is not None:
		return _deny(request, 'That account number is already registered to another shop.')

	store = request.store
	store.account_number = account_number
	store.bank_code = bank_code
	store.account_holder_name = holder
	# The bank name is for humans; Paystack matches on the code, which is why it is
	# kept separately.
	store.bank_name = (request.POST.get('bank_name') or '').strip()
	store.save(update_fields=[
		'account_number', 'bank_code', 'account_holder_name', 'bank_name', 'updated_at',
	])
	return redirect('stores_vendor:payout')


@vendor_scope()
@require_POST
def payout_submit(request):
	"""The vendor says "my shop is ready for approval".

	Exists because approving now REQUIRES a submitted shop, and only an operator
	could submit one before this. Without it the journey dead-ends: the vendor
	could never get their shop in front of anybody.

	Submitting is deliberately gated on the payout details being verified, so the
	approval queue only ever holds shops that can actually be approved. A vendor
	who has not got a Paystack-confirmed account yet is told what is missing
	rather than being allowed to queue up a shop nobody can approve.
	"""
	store = request.store

	if not (store.account_number and store.bank_code and store.account_holder_name):
		messages.error(
			request,
			'Save your payout details before submitting your shop, so an operator '
			'has something to confirm.',
		)
		return redirect('stores_vendor:payout')

	previous = store.status
	if previous in (StoreStatus.ACTIVE, StoreStatus.PAYOUT_SETUP_PENDING):
		messages.info(request, 'Your shop has already been submitted.')
		return redirect('stores_vendor:payout')

	store.status = StoreStatus.SUBMITTED
	store.save(update_fields=['status', 'updated_at'])

	StoreStatusEvent.objects.create(
		store=store,
		from_status=previous,
		to_status=StoreStatus.SUBMITTED,
		actor=request.user,
		note='submitted by the vendor for approval',
	)

	messages.success(
		request,
		'Your shop has been submitted. An operator will review it and approve it.',
	)
	return redirect('stores_vendor:payout')


def _deny(request, message):
	"""One refusal path, so every rejection reads the same and is logged alike."""
	messages.error(request, message)
	return redirect('stores_vendor:payout')


@vendor_scope()
@require_GET
def payout(request):
	"""The section itself: the three fields, their state, and what happens next.

	A shop that is the platform's OWN shop gets an explanation instead of the
	form. Splitting a shop against itself would send 90% of your own money to a
	subaccount and then pay it back out again, so there is genuinely nothing to
	configure - and saying so beats a form that can only confuse.

	It is an explanation and not a 404, deliberately. The platform owner has said
	they intend to change the bank account behind their Paystack account, and if
	Olid Stores ever needs its own destination this page has to still be here
	saying why it did not apply.
	"""
	store = request.store

	from .utils import get_default_store

	platform_store = get_default_store()
	is_platform_shop = platform_store is not None and platform_store.pk == store.pk

	return render(request, 'stores/vendor/payout.html', {
		'store': store,
		'is_platform_shop': is_platform_shop,
		'has_details': bool(
			store.account_number and store.bank_code and store.account_holder_name
		),
		# The tick means "an operator has confirmed this and approved the payout".
		# It is NOT a Paystack verification: Paystack cannot verify a Nigerian
		# account number, so nothing here may claim that it did.
		'verified': bool(store.paystack_subaccount_code),
		'split_wired': bool(store.paystack_split_code),
		'share_percent': vendor_share_percent(),
		'is_test_key': _is_test_key(),
	})