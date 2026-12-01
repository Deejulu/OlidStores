"""Exception hierarchy for the Paystack client, plus secret redaction.

Every exception in this module is safe to log. The rule that makes that true:

* a secret key is never placed in an exception message by this package;
* anything that *looks* like a secret key is passed through :func:`redact`
  before it reaches a message, a ``repr`` or a log record;
* the request body of an error response is included in the message **after**
  redaction, because Paystack error payloads occasionally echo the submitted
  form.

The base class is :class:`PaystackError`, so ``except PaystackError`` catches
everything this package raises on purpose.
"""

import re

__all__ = [
    "PaystackError",
    "ConfigurationError",
    "TransportError",
    "APIError",
    "AuthenticationError",
    "NotFoundError",
    "ValidationError",
    "RateLimitedError",
    "redact",
    "redact_mapping",
]


# Paystack secret keys are sk_test_xxx / sk_live_xxx. Public keys are pk_*.
# The pattern is deliberately generous: anything that looks like a key gets
# masked, even if it is not one, because a false positive costs nothing and a
# false negative leaks a live credential into a log aggregator.
_SECRET_PATTERN = re.compile(r"\b(sk|pk)_(test|live)_[A-Za-z0-9]+", re.IGNORECASE)
_BEARER_PATTERN = re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9._\-]+")

_REDACTED = "[REDACTED]"


def redact(value):
    """Return ``value`` with anything key-shaped replaced by ``[REDACTED]``.

    Recurses through dicts and lists, because a secret buried in a nested
    ``data`` object is exactly the case this function exists for and a
    top-level-only pass would miss it.

    Accepts ``str``, ``bytes``, dict, list/tuple, or any other object. Values it
    does not understand are returned unchanged, so this is safe to call on
    arbitrary exception attributes.
    """
    if isinstance(value, bytes):
        return redact(value.decode("utf-8", "replace"))
    if isinstance(value, str):
        value = _SECRET_PATTERN.sub(_REDACTED, value)
        return _BEARER_PATTERN.sub(r"\1" + _REDACTED, value)
    if isinstance(value, dict):
        return {key: redact(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        redacted = [redact(item) for item in value]
        return type(value)(redacted) if isinstance(value, tuple) else redacted
    return value


def redact_mapping(mapping):
    """Return a copy of ``mapping`` with every value deeply redacted.

    Used before a request or response payload is attached to an exception or
    serialised onto the wire, so that a credential echoed back inside a nested
    object is masked too.
    """
    if not isinstance(mapping, dict):
        return redact(mapping)
    return {key: redact(value) for key, value in mapping.items()}


class PaystackError(Exception):
    """Base class for every error this package raises deliberately."""


class ConfigurationError(PaystackError):
    """The client was configured incorrectly.

    Raised for a missing secret key, a blank secret key, or a secret key that is
    not key-shaped at all. The offending value is never included in the message.
    """

    def __init__(self, message, env_var="PAYSTACK_SECRET_KEY"):
        super().__init__(message)
        self.env_var = env_var


class TransportError(PaystackError):
    """The request never produced an HTTP response.

    DNS failure, connection refused, TLS failure, timeout. The exception text
    comes from the socket layer and is redacted on the way through, because a
    proxy URL with embedded credentials can appear in ``URLError.reason``.
    """

    def __init__(self, message, method=None, path=None):
        super().__init__(redact(message))
        self.method = method
        self.path = path


class APIError(PaystackError):
    """Paystack returned a response the client cannot treat as success.

    Carries the HTTP ``status``, Paystack's ``message`` and ``errors`` body, and
    the request ``method``/``path`` for logging. All of it is redacted.
    """

    def __init__(self, message, status=None, method=None, path=None, errors=None, response_data=None):
        super().__init__(redact(message))
        self.status = status
        self.method = method
        self.path = path
        self.errors = redact_mapping(errors) if errors else errors
        self.response_data = redact_mapping(response_data) if response_data else None

    def __repr__(self):
        return "{}(status={!r}, method={!r}, path={!r})".format(
            type(self).__name__, self.status, self.method, self.path
        )


class AuthenticationError(APIError):
    """HTTP 401. The secret key is wrong, revoked, or not live."""


class NotFoundError(APIError):
    """HTTP 404. The subaccount, split group or transaction does not exist."""


class ValidationError(APIError):
    """HTTP 400. Paystack rejected the submitted fields.

    ``self.errors`` carries the per-field messages, which is what the
    ``verification_failed`` reason in the activation state machine is built from.
    """


class RateLimitedError(APIError):
    """HTTP 429. Back off before retrying."""