"""A dependency-light Paystack client for subaccounts, splits and refunds.

Why this exists
---------------
Under the one-vendor-per-checkout model the platform needs four things from
Paystack that the existing ad-hoc verification code does not cover:

1. **Subaccounts** — one settlement bank account per vendor, with a percentage
   charge for the platform.
2. **Split groups** — the reusable configuration that binds a transaction to
   those subaccounts, so the platform does not have to rebuild the split on
   every checkout.
3. **A verification story** — reading a subaccount or split group back and
   comparing it against what the platform submitted, so the vendor activation
   state machine has a ``reason`` when bank verification fails.
4. **A refund story** — including the partial refund against an already-settled
   transaction, which is the single most important open unknown in the project
   (see ``docs/spec/APPENDIX_A5`` / the P0-a split test script).

Design constraints
------------------
* **Standard library only.** No ``requests``, no Django. The package imports
  cleanly in a management command, a script, or a test.
* **The HTTP layer is injectable.** Every request goes through a ``Transport``.
  Tests inject ``FakeTransport`` and never touch the network; the test suite has
  no network access of any kind.
* **Secrets are read from the environment and never leave.** The secret key is
  never logged, never printed, never in a ``repr``, and never in an exception
  message. ``errors.redact`` is applied to everything that can carry one.
* **Money is explicit.** Paystack accepts and returns amounts in the currency's
  *subunit* (kobo for NGN). Passing naira where kobo is expected is a silent
  100x error, so the conversion is a named, tested helper rather than an
  inline ``* 100``.

The interface the activation wiring expects
------------------------------------------
:meth:`PaystackClient.verify_settlement_account` returns a
:class:`SettlementAccountVerification` whose ``ok`` and ``reason`` map directly
onto the ``PAYOUT_SETUP_SUCCEEDED`` / ``PAYOUT_SETUP_FAILED`` events in
``paystack.activation``. That is the only intended bridge between the two halves
of this package, and it carries no ``Store`` knowledge.
"""

import json
import os
import socket
import urllib.error
import urllib.parse
import urllib.request
from decimal import Decimal, InvalidOperation

from .errors import (
    APIError,
    AuthenticationError,
    ConfigurationError,
    NotFoundError,
    RateLimitedError,
    TransportError,
    ValidationError,
    redact,
    redact_mapping,
)

__all__ = [
    "HTTPResponse",
    "PaystackClient",
    "SettlementAccountVerification",
    "UrllibTransport",
    "FakeTransport",
    "to_subunit",
    "from_subunit",
    "is_live_key",
    "is_test_key",
    "require_live_key",
    "SECRET_KEY_ENV_VAR",
    "BASE_URL_ENV_VAR",
    "DEFAULT_BASE_URL",
]

SECRET_KEY_ENV_VAR = "PAYSTACK_SECRET_KEY"
BASE_URL_ENV_VAR = "PAYSTACK_BASE_URL"
DEFAULT_BASE_URL = "https://api.paystack.co"
DEFAULT_TIMEOUT = 20.0
DEFAULT_USER_AGENT = "OlidStores/1.0 (+https://olidstores.com)"

#: Percentages Paystack accepts on a subaccount, inclusive.
MIN_PERCENTAGE_CHARGE = Decimal("0.00")
MAX_PERCENTAGE_CHARGE = Decimal("100.00")


# --------------------------------------------------------------------------- #
# Key handling
# --------------------------------------------------------------------------- #

def is_live_key(secret_key):
    """True when ``secret_key`` is a Paystack **live** secret key (``sk_live_``)."""
    return bool(secret_key) and str(secret_key).strip().lower().startswith("sk_live_")


def is_test_key(secret_key):
    """True when ``secret_key`` is a Paystack **test** secret key (``sk_test_``)."""
    return bool(secret_key) and str(secret_key).strip().lower().startswith("sk_test_")


def require_live_key(secret_key, purpose="this operation"):
    """Raise :class:`ConfigurationError` unless ``secret_key`` is a live key.

    Used by the P0-a split test so that a live-money script can never be pointed
    at the sandbox by accident, and the reverse. The offending key is never
    echoed back.
    """
    if not secret_key:
        raise ConfigurationError(
            "{} requires a live Paystack secret key. Set the {} environment "
            "variable.".format(purpose, SECRET_KEY_ENV_VAR)
        )
    if is_test_key(secret_key):
        raise ConfigurationError(
            "{} requires a LIVE Paystack secret key, but a TEST key (sk_test_) "
            "was supplied. Refusing to continue. Set {} to an sk_live_ key. "
            "The value supplied is not shown here.".format(purpose, SECRET_KEY_ENV_VAR)
        )
    if not is_live_key(secret_key):
        raise ConfigurationError(
            "{} requires a Paystack secret key beginning sk_live_. The value "
            "supplied is not shown here.".format(purpose)
        )
    return secret_key


def _redacted_key(secret_key):
    """A safe-to-print description of a key: its class and length, never its value."""
    if not secret_key:
        return "<unset>"
    text = str(secret_key).strip()
    if is_live_key(text):
        kind = "sk_live_"
    elif is_test_key(text):
        kind = "sk_test_"
    elif text.lower().startswith("pk_"):
        kind = "pk_"
    else:
        kind = ""
    return "{}[REDACTED, len={}]".format(kind, len(text))


# --------------------------------------------------------------------------- #
# Money
# --------------------------------------------------------------------------- #

def to_subunit(amount, exponent=2):
    """Convert a major-unit amount to Paystack's minor-unit integer.

    ``to_subunit(Decimal("1500.50"))`` -> ``150050`` for NGN (exponent 2).
    A ``float`` is accepted but routed through ``str`` first, so that
    ``to_subunit(1500.50)`` does not produce ``150049`` the way naive float
    arithmetic does.
    """
    if isinstance(amount, bool):
        raise TypeError("amount must be numeric, not a bool")
    if isinstance(amount, float):
        amount = str(amount)
    try:
        value = Decimal(str(amount))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError("amount {!r} is not a valid numeric amount".format(amount))
    scaled = value.scaleb(exponent)
    if scaled != scaled.to_integral_value():
        raise ValueError(
            "amount {} has more precision than the currency allows at exponent "
            "{}".format(value, exponent)
        )
    return int(scaled)


def from_subunit(value, exponent=2):
    """Convert a Paystack minor-unit integer back to a :class:`~decimal.Decimal`."""
    return Decimal(str(value)).scaleb(-exponent)


# --------------------------------------------------------------------------- #
# Transport
# --------------------------------------------------------------------------- #

class HTTPResponse:
    """A minimal HTTP response. Deliberately small so tests can build one."""

    __slots__ = ("status", "headers", "body", "url")

    def __init__(self, status, headers=None, body=b"", url=None):
        self.status = int(status)
        self.headers = dict(headers or {})
        self.body = body if isinstance(body, bytes) else str(body).encode("utf-8")
        self.url = url

    @property
    def ok(self):
        return 200 <= self.status < 300

    def json(self):
        """Parse the body as JSON, returning ``{}`` for an empty body."""
        if not self.body:
            return {}
        try:
            return json.loads(self.body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return {}

    def __repr__(self):
        return "HTTPResponse(status={!r}, len={})".format(self.status, len(self.body))


class UrllibTransport:
    """The real network transport, built on :mod:`urllib.request`.

    Never used in the test suite. Tests inject :class:`FakeTransport` instead.

    Two things this transport has to get right that are easy to miss:

    * A ``User-Agent`` must be sent. Paystack sits behind an edge that rejects
      urllib's default signature with ``HTTP 403`` and body ``error code:
      1010``, on every endpoint, before the request reaches the API. Because
      the failure is uniform it reads like a permissions problem and is not
      one.
    * Test-mode subaccount creation still validates real Nigerian bank
      details, so ``settlement_bank`` plus a plausible 10-digit
      ``account_number`` is required even with an ``sk_test_`` key. Dummy
      values such as ``0123456789`` are rejected with "Account details are
      invalid". Use :meth:`create_subaccount`'s own documentation, or the live
      script, rather than retrying placeholder numbers.
    """

    def send(self, method, url, headers, body, timeout):
        request = urllib.request.Request(url=url, data=body, method=method)
        for name, value in headers.items():
            request.add_header(name, value)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return HTTPResponse(
                    status=response.status,
                    headers=dict(response.headers.items()),
                    body=response.read(),
                    url=url,
                )
        except urllib.error.HTTPError as exc:
            # A non-2xx response is a *response*, not a transport failure. Read
            # the body so the client can raise the right APIError subclass.
            try:
                payload = exc.read()
            except Exception:
                payload = b""
            return HTTPResponse(status=exc.code, headers=dict(exc.headers or {}), body=payload, url=url)
        except (urllib.error.URLError, socket.timeout, OSError) as exc:
            raise TransportError(
                "{} {} failed: {}".format(method, urllib.parse.urlsplit(url).path, exc),
                method=method,
                path=urllib.parse.urlsplit(url).path,
            ) from None


class FakeTransport:
    """A scripted transport for tests. Records requests; never opens a socket.

    ``responses`` is a list of :class:`HTTPResponse` (or an exception instance,
    which is raised instead) consumed in order. The last response is reused once
    the list is exhausted, which keeps tests that loop simple.
    """

    def __init__(self, responses=None):
        self.responses = list(responses or [])
        self.requests = []
        self._index = 0

    def queue(self, *responses):
        """Append responses to be returned by subsequent calls."""
        self.responses.extend(responses)
        return self

    def send(self, method, url, headers, body, timeout):
        self.requests.append({
            "method": method,
            "url": url,
            "headers": dict(headers),
            "body": body,
            "timeout": timeout,
        })
        if not self.responses:
            return HTTPResponse(status=200, body=b'{"status":true,"data":{}}')
        index = min(self._index, len(self.responses) - 1)
        self._index += 1
        response = self.responses[index]
        if isinstance(response, BaseException):
            raise response
        return response

    @property
    def call_count(self):
        return len(self.requests)

    @property
    def last_request(self):
        return self.requests[-1] if self.requests else None

    def last_json_body(self):
        """The JSON body of the most recent request, or ``{}``."""
        request = self.last_request
        if not request or not request["body"]:
            return {}
        try:
            return json.loads(request["body"].decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return {}


# --------------------------------------------------------------------------- #
# Verification result
# --------------------------------------------------------------------------- #

class SettlementAccountVerification:
    """The outcome of checking a vendor's payout account against Paystack.

    Attributes map one-to-one onto the activation state machine:

    ``ok``
        True when the processor accepted the account. Drives
        ``PAYOUT_SETUP_SUCCEEDED``.
    ``reason``
        A human-readable explanation. Drives ``PAYOUT_SETUP_FAILED`` and is
        mandatory for that transition, so it is never empty when ``ok`` is False.
    ``code``
        The Paystack subaccount code, present on success. This is what gets
        stored against the shop's payout configuration.
    ``mismatches``
        Field-by-field differences between what the platform submitted and what
        the processor returned. Empty on success.
    """

    __slots__ = ("ok", "reason", "code", "subaccount", "mismatches", "status_code", "raw")

    def __init__(self, ok, reason="", code=None, subaccount=None, mismatches=None,
                 status_code=None, raw=None):
        self.ok = bool(ok)
        self.reason = reason or ""
        self.code = code
        self.subaccount = subaccount or {}
        self.mismatches = list(mismatches or [])
        self.status_code = status_code
        self.raw = redact_mapping(raw) if isinstance(raw, dict) else raw

    def __bool__(self):
        return self.ok

    def __repr__(self):
        return "SettlementAccountVerification(ok={!r}, code={!r}, mismatches={})".format(
            self.ok, self.code, self.mismatches
        )


# --------------------------------------------------------------------------- #
# Client
# --------------------------------------------------------------------------- #

class PaystackClient:
    """A Paystack REST client scoped to what the marketplace actually needs.

    ``PaystackClient()`` reads the secret key from ``PAYSTACK_SECRET_KEY``.
    Passing ``secret_key`` explicitly is supported for tests; the value is never
    stored on any public attribute and never appears in ``repr(self)``.
    """

    def __init__(self, secret_key=None, base_url=None, transport=None, timeout=DEFAULT_TIMEOUT):
        key = secret_key if secret_key is not None else os.environ.get(SECRET_KEY_ENV_VAR, "")
        if not key or not str(key).strip():
            raise ConfigurationError(
                "No Paystack secret key. Set the {} environment variable or pass "
                "secret_key explicitly.".format(SECRET_KEY_ENV_VAR)
            )
        self._secret_key = str(key).strip()
        self.base_url = (base_url or os.environ.get(BASE_URL_ENV_VAR) or DEFAULT_BASE_URL).rstrip("/")
        self.transport = transport or UrllibTransport()
        self.timeout = timeout

    def __repr__(self):
        return "PaystackClient(key={}, base_url={!r})".format(
            _redacted_key(self._secret_key), self.base_url
        )

    __str__ = __repr__

    # -- low level ---------------------------------------------------------- #

    def _headers(self):
        return {
            "Authorization": "Bearer {}".format(self._secret_key),
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Cache-Control": "no-cache",
            # Paystack sits behind an edge that rejects the default
            # urllib signature with "error code: 1010" and HTTP 403 before the
            # request ever reaches the API. Every endpoint returns the same
            # 403, so it looks like a permissions problem and is not one. An
            # explicit User-Agent is required.
            "User-Agent": DEFAULT_USER_AGENT,
        }

    def _url(self, path, query=None):
        url = "{}/{}".format(self.base_url, path.lstrip("/"))
        if query:
            clean = {k: v for k, v in query.items() if v is not None}
            if clean:
                url = "{}?{}".format(url, urllib.parse.urlencode(clean, doseq=True))
        return url

    def _request(self, method, path, payload=None, query=None):
        """Perform one request and return Paystack's ``data`` payload."""
        body = None
        if payload is not None:
            body = json.dumps(redact_mapping(payload)).encode("utf-8")

        url = self._url(path, query)
        try:
            response = self.transport.send(method, url, self._headers(), body, self.timeout)
        except TransportError:
            raise
        except Exception as exc:  # pragma: no cover - defensive
            raise TransportError(
                "{} {} failed: {}".format(method, path, exc), method=method, path=path
            ) from None

        data = response.json()
        if not response.ok or not data.get("status", False):
            raise self._error_for(response, data, method, path)

        return data.get("data")

    @staticmethod
    def _error_for(response, data, method, path):
        message = data.get("message") or "Paystack returned HTTP {}".format(response.status)
        errors = data.get("errors")
        common = {
            "status": response.status,
            "method": method,
            "path": path,
            "errors": errors,
            "response_data": data,
        }
        if response.status == 401:
            return AuthenticationError(message, **common)
        if response.status == 404:
            return NotFoundError(message, **common)
        if response.status == 400:
            return ValidationError(message, **common)
        if response.status == 429:
            return RateLimitedError(message, **common)
        return APIError(message, **common)

    # -- subaccounts -------------------------------------------------------- #

    def create_subaccount(self, business_name, settlement_bank, account_number,
                          percentage_charge, currency="NGN", email=None, phone=None,
                          metadata=None, slug=None, primary_contact_name=None,
                          primary_contact_email=None, primary_contact_phone=None,
                          address=None):
        """Register a vendor's settlement bank account as a Paystack subaccount.

        ``percentage_charge`` is the platform's share of the **split**, expressed
        as a percentage. Under the one-vendor-per-checkout model this is the one
        global commission percentage plus the platform's own retained amount;
        there is no per-vendor override, so the caller supplies the single global
        value for every vendor.
        """
        if not business_name:
            raise ValueError("business_name is required")
        if not settlement_bank:
            raise ValueError("settlement_bank is required")
        if not account_number:
            raise ValueError("account_number is required")

        charge = Decimal(str(percentage_charge))
        if charge < MIN_PERCENTAGE_CHARGE or charge > MAX_PERCENTAGE_CHARGE:
            raise ValueError(
                "percentage_charge must be between {} and {}, got {}".format(
                    MIN_PERCENTAGE_CHARGE, MAX_PERCENTAGE_CHARGE, charge
                )
            )

        payload = {
            "business_name": business_name,
            "settlement_bank": settlement_bank,
            "account_number": str(account_number),
            "percentage_charge": str(charge),
            "currency": currency,
        }
        optional = {
            "email": email,
            "phone": phone,
            "metadata": metadata,
            "slug": slug,
            "address": address,
            "primary_contact_name": primary_contact_name,
            "primary_contact_email": primary_contact_email,
            "primary_contact_phone": primary_contact_phone,
        }
        payload.update({k: v for k, v in optional.items() if v is not None})
        return self._request("POST", "/subaccount", payload)

    def update_subaccount(self, code_or_id, active=None, settlement_bank=None,
                          percentage_charge=None, business_name=None, account_number=None):
        """Update an existing subaccount by its code or numeric id."""
        if code_or_id is None or str(code_or_id).strip() == "":
            raise ValueError("code_or_id is required")

        payload = {"code_or_id": str(code_or_id)}
        if active is not None:
            payload["active"] = bool(active)
        if settlement_bank is not None:
            payload["settlement_bank"] = settlement_bank
        if account_number is not None:
            payload["account_number"] = str(account_number)
        if business_name is not None:
            payload["business_name"] = business_name
        if percentage_charge is not None:
            charge = Decimal(str(percentage_charge))
            if charge < MIN_PERCENTAGE_CHARGE or charge > MAX_PERCENTAGE_CHARGE:
                raise ValueError(
                    "percentage_charge must be between {} and {}, got {}".format(
                        MIN_PERCENTAGE_CHARGE, MAX_PERCENTAGE_CHARGE, charge
                    )
                )
            payload["percentage_charge"] = str(charge)
        return self._request("PUT", "/subaccount/update", payload)

    def get_subaccount(self, code_or_id):
        """Read a subaccount back. This is the first half of verification."""
        return self._request("GET", "/subaccount/{}".format(str(code_or_id).strip()))

    def list_subaccounts(self, page=1, per_page=50):
        return self._request("GET", "/subaccount", query={"page": page, "perPage": per_page})

    # -- split configuration ------------------------------------------------ #

    def create_split(self, split_code, split_type, currency, subaccounts,
                     bearer_type, bearer_subaccount=None, name=None, metadata=None):
        """Create a reusable split configuration.

        ``subaccounts`` is a list of ``{"subaccount": <code>, "share": <int>}``.
        ``share`` values are integers in the currency's subunit and must total
        at most 100 (the remainder goes to the main account).
        """
        payload = {
            "type": split_type,
            "currency": currency,
            "subaccounts": self._validate_shares(subaccounts),
            "bearer_type": bearer_type,
        }
        if name:
            payload["name"] = name
        if split_code:
            payload["split_code"] = split_code
        if bearer_subaccount is not None:
            payload["bearer_subaccount"] = bearer_subaccount
        if metadata is not None:
            payload["metadata"] = metadata
        return self._request("POST", "/split", payload)

    @staticmethod
    def _validate_shares(subaccounts):
        """Ensure share values are integers totalling 100, before the API does it."""
        if not subaccounts:
            raise ValueError("subaccounts must contain at least one entry")
        normalised = []
        for entry in subaccounts:
            if "subaccount" not in entry or "share" not in entry:
                raise ValueError("each subaccount entry needs 'subaccount' and 'share'")
            share = entry["share"]
            if isinstance(share, bool) or not isinstance(share, (int,)):
                raise ValueError("split shares must be ints in the currency subunit")
            if share < 0:
                raise ValueError("split shares must not be negative")
            normalised.append({"subaccount": entry["subaccount"], "share": share})
        total = sum(entry["share"] for entry in normalised)
        if total > 100:
            raise ValueError("split shares must total at most 100, got {}".format(total))
        return normalised

    def get_split(self, split_code_or_id):
        return self._request("GET", "/split/{}".format(str(split_code_or_id).strip()))

    def update_split(self, split_code_or_id, active=None, name=None):
        payload = {"split_code_or_id": str(split_code_or_id).strip()}
        if active is not None:
            payload["active"] = bool(active)
        if name is not None:
            payload["name"] = name
        return self._request("PUT", "/split/update", payload)

    def list_splits(self):
        return self._request("GET", "/split")

    def add_update_subaccount_split(self, split_code, subaccount, share):
        """Add a subaccount to an existing split, or change its share."""
        if isinstance(share, bool) or not isinstance(share, int):
            raise ValueError("split shares must be ints in the currency subunit")
        return self._request(
            "POST",
            "/split/add_update_subaccount",
            {"split_code": split_code, "subaccount": subaccount, "share": share},
        )

    def remove_subaccount_split(self, split_code, subaccount):
        return self._request(
            "POST",
            "/split/remove_subaccount",
            {"split_code": split_code, "subaccount": subaccount},
        )

    # -- split groups ------------------------------------------------------- #

    def create_split_group(self, group_name, group_type, currency, subaccounts,
                           bearer_type, bearer=None, bearer_subaccount=None, metadata=None):
        """Create a split **group** and initialise a transaction with it.

        A split group is the shape this platform wants: a named, reusable
        configuration that a checkout can reference, instead of rebuilding the
        split on every transaction. One checkout creates one group usage, so the
        group here binds the platform to exactly one vendor subaccount.
        """
        payload = {
            "name": group_name,
            "type": group_type,
            "currency": currency,
            "subaccounts": self._validate_shares(subaccounts),
            "bearer_type": bearer_type,
        }
        if bearer is not None:
            payload["bearer"] = bearer
        if bearer_subaccount is not None:
            payload["bearer_subaccount"] = bearer_subaccount
        if metadata is not None:
            payload["metadata"] = metadata
        return self._request("POST", "/split/group", payload)

    def get_split_group(self, id_or_code):
        """Read a split group back. The second half of verification."""
        return self._request("GET", "/split/group/{}".format(str(id_or_code).strip()))

    def update_split_group(self, id_or_code, name=None, active=None, subaccounts=None):
        payload = {"id_or_code": str(id_or_code).strip()}
        if name is not None:
            payload["name"] = name
        if active is not None:
            payload["active"] = bool(active)
        if subaccounts is not None:
            payload["subaccounts"] = self._validate_shares(subaccounts)
        return self._request("PUT", "/split/group/update", payload)

    def delete_split_group(self, id_or_code):
        return self._request("DELETE", "/split/group/{}".format(str(id_or_code).strip()))

    # NOTE: there is deliberately no `list_split_groups()`. Paystack exposes
    # GET /split for listing splits and GET /split/:id_or_code for one split;
    # GET /split/group is not an endpoint and answers "Please provide a valid
    # split ID or code". Split groups are managed one at a time by
    # create_split_group / update_split_group / delete_split_group and the
    # add/remove subaccount calls. A previous version of this client had a
    # list_split_groups() that hit the non-existent endpoint; it was removed
    # rather than left as a method that always fails.

    # -- transactions ------------------------------------------------------- #

    def initialize_transaction(self, reference, amount, email, currency="NGN",
                              split_code=None, split_group=None, callback_url=None,
                              metadata=None, plan=None, channels=None, subaccount=None):
        """Start a charge.

        ``amount`` is in **major units** (naira) and is converted to the
        currency subunit here. Supply exactly one of ``split_code``,
        ``split_group`` or ``subaccount`` when the charge must settle somewhere
        other than the main account.
        """
        if not reference:
            raise ValueError("reference is required")
        if not email:
            raise ValueError("email is required")

        chosen = [name for name, value in
                   (("split_code", split_code), ("split_group", split_group),
                    ("subaccount", subaccount)) if value]
        if len(chosen) > 1:
            raise ValueError(
                "supply at most one of split_code / split_group / subaccount, "
                "got {}".format(", ".join(chosen))
            )

        payload = {
            "reference": reference,
            "amount": to_subunit(amount),
            "email": email,
            "currency": currency,
        }
        optional = {
            "split_code": split_code,
            "split_group": split_group,
            "subaccount": subaccount,
            "callback_url": callback_url,
            "metadata": metadata,
            "plan": plan,
            "channels": channels,
        }
        payload.update({k: v for k, v in optional.items() if v is not None})
        return self._request("POST", "/transaction/initialize", payload)

    def verify_transaction(self, reference):
        """Confirm a charge and read back its settlement details.

        This is the call that reveals where the money went, which is what the
        live split test interrogates for questions (a), (b) and (c).
        """
        if not reference:
            raise ValueError("reference is required")
        return self._request("GET", "/transaction/verify/{}".format(reference))

    def list_transactions(self, customer=None, terminalid=None, status=None,
                          from_date=None, to_date=None, amount=None, page=1, per_page=50):
        return self._request("GET", "/transaction", query={
            "customer": customer,
            "terminalid": terminalid,
            "status": status,
            "from": from_date,
            "to": to_date,
            "amount": amount,
            "page": page,
            "perPage": per_page,
        })

    # -- refunds ----------------------------------------------------------- #

    def refund(self, reference, amount=None, currency="NGN", reason=None,
               customer_note=None, merchant_note=None, refundable_token=None):
        """Refund a transaction, in full or in part.

        ``amount`` is in **major units**. Omitting it refunds the full remaining
        balance.

        **This is the call the P0-a split test exists to characterise.**
        A partial refund against a transaction whose split has already settled to
        a vendor's bank account is the normal case under this model, and where
        the money comes back from is unresolved. See
        ``docs/spec/APPENDIX_A3_REFUND_CHARGEBACK_FLOW.md`` A3.4.
        """
        if not reference:
            raise ValueError("reference is required")
        payload = {"reference": reference}
        if amount is not None:
            payload["amount"] = to_subunit(amount)
        if currency is not None:
            payload["currency"] = currency
        optional = {
            "reason": reason,
            "customer_note": customer_note,
            "merchant_note": merchant_note,
            "refundable_token": refundable_token,
        }
        payload.update({k: v for k, v in optional.items() if v is not None})
        return self._request("POST", "/refund", payload)

    def list_refunds(self, transaction=None, from_date=None, to_date=None,
                     currency=None, page=1, per_page=50):
        return self._request("GET", "/refund", query={
            "transaction": transaction,
            "from": from_date,
            "to": to_date,
            "currency": currency,
            "page": page,
            "perPage": per_page,
        })

    def get_refund(self, refund_id):
        return self._request("GET", "/refund/{}".format(str(refund_id).strip()))

    # -- ledger ------------------------------------------------------------- #

    def balance(self):
        return self._request("GET", "/balance")

    def balance_ledger(self, page=1, per_page=50):
        return self._request("GET", "/balance/ledger", query={"page": page, "perPage": per_page})

    # -- verification bridge ------------------------------------------------ #

    def list_banks(self, country="nigeria", currency="NGN"):
        """Every bank Paystack will accept a settlement account at.

        NB: `use_cursor` is deliberately NOT used here. With it set, Paystack
        answers with a single 50-row cursor page - which silently omits most of
        the country. Access, GTBank, First and Zenith were all missing from the
        dropdown until this was found. A plain request returns the full list.

        Duplicates are collapsed by code: the endpoint returns a handful of
        codes twice, which would show the same bank twice in a <select>.
        """
        data = self._request("GET", "/bank", query={
            "country": country,
            "currency": currency,
            "per_page": 500,
        })
        rows = data.get("data") if isinstance(data, dict) else data
        by_code = {}
        for row in rows or []:
            code = row.get("code")
            if code and code not in by_code:
                by_code[code] = {
                    "name": row.get("name"),
                    "code": code,
                    "country": row.get("country"),
                    "currency": row.get("currency"),
                }
        return list(by_code.values())

    def verify_bank_account(self, account_number, bank_code):
        """Confirm an account number belongs to a real bank account.

        A PURE CHECK. Paystack's resolve-account endpoint reads the account back and
        returns the name it is held under, and creates nothing. That distinction
        matters:

          * a vendor who mistypes is told they are wrong without leaving an
            orphan subaccount in the Paystack dashboard for an operator to clean up
          * it works in test mode, where subaccount creation is not always
            available, so the check can be exercised before live keys exist
          * the subaccount itself is created later, when an operator approves the
            payout, which is the only moment it needs to exist

        Returns (ok, account_name, reason). `account_name` is what the bank holds,
        which is how a vendor finds out their account is under a slightly different
        name than they typed.
        """
        account_number = str(account_number or '').strip()
        bank_code = str(bank_code or '').strip()
        if not account_number:
            return False, '', 'account_number is required'
        if not bank_code:
            return False, '', 'bank_code is required'

        try:
            data = self._request(
                'GET', '/bank/resolve',
                query={'account_number': account_number, 'bank_code': bank_code},
            )
        except ValidationError as exc:
            # Paystack answers a bad account number with 400 and says why in the
            # body. That message is the whole point of the tick, so it is passed on
            # rather than flattened into "invalid".
            reason = self._reason_from_errors(exc)
            return False, '', reason or 'Paystack would not confirm this account.'
        except (AuthenticationError, NotFoundError) as exc:
            return False, '', 'Paystack rejected the lookup: {}'.format(exc)

        name = (data or {}).get('account_name') or ''
        if not name:
            return False, '', 'Paystack returned no account name for this number.'
        return True, name, ''

    def verify_settlement_account(self, business_name, settlement_bank, account_number,
                                  percentage_charge, subaccount_code=None,
                                  currency="NGN"):
        """Verify a vendor's payout account, and explain any failure.

        Reads the subaccount back from Paystack and compares the fields the
        platform submitted against what the processor actually holds. The result
        carries a ``reason`` that is non-empty whenever ``ok`` is False, which is
        what the ``PAYOUT_SETUP_FAILED`` transition requires.

        This is the intended seam between the client and
        ``paystack.activation``. It knows nothing about ``Store`` and returns no
        model instances.
        """
        submitted = {
            "business_name": business_name,
            "settlement_bank": settlement_bank,
            "account_number": str(account_number),
            "percentage_charge": str(Decimal(str(percentage_charge))),
        }

        try:
            if subaccount_code:
                subaccount = self.get_subaccount(subaccount_code)
            else:
                subaccount = self.create_subaccount(
                    business_name=business_name,
                    settlement_bank=settlement_bank,
                    account_number=account_number,
                    percentage_charge=percentage_charge,
                    currency=currency,
                )
        except ValidationError as exc:
            reason = self._reason_from_errors(exc)
            return SettlementAccountVerification(
                ok=False, reason=reason, status_code=exc.status, raw={"message": str(exc)}
            )
        except (AuthenticationError, NotFoundError) as exc:
            return SettlementAccountVerification(
                ok=False,
                reason="Paystack rejected the payout account lookup: {}".format(exc),
                status_code=exc.status,
                raw={"message": str(exc)},
            )

        mismatches = self._compare_payout_fields(submitted, subaccount)
        code = subaccount.get("code") or subaccount.get("subaccount_code")

        if mismatches:
            return SettlementAccountVerification(
                ok=False,
                reason="Paystack holds different payout details than were submitted: "
                       + "; ".join(mismatches),
                code=code,
                subaccount=subaccount,
                mismatches=mismatches,
                status_code=200,
                raw=subaccount,
            )

        if subaccount.get("active") is False:
            return SettlementAccountVerification(
                ok=False,
                reason="Paystack accepted the account but reports it as inactive.",
                code=code,
                subaccount=subaccount,
                status_code=200,
                raw=subaccount,
            )

        return SettlementAccountVerification(
            ok=True,
            reason="Payout account verified by Paystack.",
            code=code,
            subaccount=subaccount,
            status_code=200,
            raw=subaccount,
        )

    @staticmethod
    def _reason_from_errors(exc):
        """Turn a Paystack 400 into the human sentence the state machine needs."""
        errors = getattr(exc, "errors", None)
        if isinstance(errors, dict):
            parts = ["{}: {}".format(field, detail) for field, detail in errors.items()]
            if parts:
                return "Paystack rejected the payout account - " + "; ".join(parts)
        if isinstance(errors, list) and errors:
            return "Paystack rejected the payout account - " + "; ".join(str(e) for e in errors)
        return "Paystack rejected the payout account: {}".format(exc)

    @staticmethod
    def _compare_payout_fields(submitted, subaccount):
        """Compare submitted payout fields against what Paystack stored.

        Paystack is expected to normalise the account number (stripping spaces,
        sometimes leading zeros) and to return the percentage charge as a string
        that may have trailing zeros. The comparison therefore normalises both
        sides rather than demanding a byte match.
        """
        mismatches = []

        bank = subaccount.get("settlement_bank")
        if bank and str(bank).strip().lower() != str(submitted["settlement_bank"]).strip().lower():
            mismatches.append(
                "settlement bank is {!r}, submitted {!r}".format(bank, submitted["settlement_bank"])
            )

        returned_number = subaccount.get("account_number")
        if returned_number is not None:
            normalised_returned = "".join(ch for ch in str(returned_number) if ch.isdigit())
            normalised_submitted = "".join(ch for ch in submitted["account_number"] if ch.isdigit())
            if normalised_returned != normalised_submitted:
                mismatches.append(
                    "account number is {!r}, submitted {!r}".format(
                        returned_number, submitted["account_number"]
                    )
                )

        returned_charge = subaccount.get("percentage_charge")
        if returned_charge is not None:
            try:
                if Decimal(str(returned_charge)) != Decimal(submitted["percentage_charge"]):
                    mismatches.append(
                        "percentage charge is {!r}, submitted {!r}".format(
                            returned_charge, submitted["percentage_charge"]
                        )
                    )
            except InvalidOperation:
                mismatches.append(
                    "percentage charge is unreadable: {!r}".format(returned_charge)
                )

        return mismatches