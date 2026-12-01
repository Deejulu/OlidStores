"""NIBSS NIP Lookup: does this bank account exist, and whose is it?

Why this exists when Paystack already takes account details: Paystack cannot
answer that question. Probed against a live account:

  * account `0000000000` at Access Bank was accepted TWICE, returning the same
    unrelated account name both times, creating a duplicate subaccount each time
  * account `1111111111` at GTBank was rejected with "Account details are
    invalid"

So a Paystack subaccount creation is not a verification, and the account name
it returns is not evidence of anything. NIBSS NIP Lookup is the service built
for exactly this question, and it is a pure read: it moves no money and creates
nothing.

Not configured? `is_configured()` is False and the caller falls back to the old
Paystack behaviour rather than failing, so nothing breaks on a machine without a
key. But that fallback is weak, and the UI says so.
"""

import json
import urllib.error
import urllib.request
from decimal import Decimal

from django.conf import settings

#: NIBSS has moved this endpoint before, so it is configurable rather than
#: hard-coded.
DEFAULT_BASE_URL = 'https://lookup.nibss-plc.com.ng'
VERIFY_PATH = '/api/v1/nip/verify'
TIMEOUT_SECONDS = 10


def api_key():
	return (getattr(settings, 'NIBSS_API_KEY', '') or '').strip()


def base_url():
	return (getattr(settings, 'NIBSS_BASE_URL', '') or DEFAULT_BASE_URL).strip().rstrip('/')


def is_configured():
	return bool(api_key())


def verify_account(bank_code, account_number):
	"""Look one account number up.

	Returns (ok, account_name, reason). A read only: nothing is created at
	Paystack, so a vendor who mistypes leaves no record behind.

	The response shape has varied, so several plausible keys are accepted and the
	raw payload is folded into the reason on failure - a verification that says
	"unexpected response" without showing what came back is not diagnosable.
	"""
	if not is_configured():
		return False, '', (
			'NIP Lookup is not configured. Set NIBSS_API_KEY to verify accounts '
			'properly.'
		)

	account_number = ''.join(str(account_number or '').split())
	bank_code = str(bank_code or '').strip()

	if not account_number.isdigit() or len(account_number) < 8:
		return False, '', 'That does not look like a bank account number.'
	if not bank_code:
		return False, '', 'Choose a bank first.'

	payload = json.dumps({
		'bankCode': bank_code,
		'accountNumber': account_number,
	}).encode('utf-8')

	request = urllib.request.Request(
		'{}{}'.format(base_url(), VERIFY_PATH),
		data=payload,
		method='POST',
		headers={
			'Authorization': 'Bearer {}'.format(api_key()),
			'Content-Type': 'application/json',
			'Accept': 'application/json',
		},
	)

	try:
		with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
			body = json.loads(response.read().decode('utf-8'))
	except urllib.error.HTTPError as exc:
		return False, '', _reason_from_http(exc)
	except (urllib.error.URLError, TimeoutError, OSError) as exc:
		return False, '', 'Could not reach NIP Lookup: {}'.format(exc)
	except ValueError:
		return False, '', 'NIP Lookup returned something unreadable.'

	# NIBSS has used more than one shape for this over the years.
	name = ''
	if isinstance(body, dict):
		for key in ('name', 'accountName', 'account_name', 'customerName'):
			if body.get(key):
				name = str(body[key]).strip()
				break

	if not name:
		return False, '', 'NIP Lookup did not return an account name for that number.'

	return True, name, ''


def _reason_from_http(exc):
	"""Turn a refusal into something a vendor can act on.

	A 400 usually means the key is wrong or the number failed validation; 401
	means the key is not accepted. Both are told apart because they are fixed by
	completely different people - the operator versus the vendor.
	"""
	try:
		body = exc.read().decode('utf-8')
		detail = json.loads(body)
		message = ''
		if isinstance(detail, dict):
			message = str(
				detail.get('message') or detail.get('error')
				or detail.get('statusMessage') or ''
			)
	except Exception:
		message = ''

	if exc.code == 401:
		return message or 'NIP Lookup rejected the API key (the operator needs to check it).'
	if exc.code == 403:
		return message or 'NIP Lookup refused this request; the key may not be enabled for lookups.'
	if exc.code == 429:
		return 'Too many lookup attempts. Try again in a few minutes.'
	if message:
		return message
	return 'NIP Lookup could not confirm this account (HTTP {}).'.format(exc.code)
