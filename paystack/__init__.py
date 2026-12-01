"""Paystack subaccounts, split groups and the vendor activation state machine.

This package is deliberately standalone:

* it imports **nothing** from Django;
* it imports **nothing** from any app in this project;
* it depends on the Python standard library only;
* it must never import or reference the ``Store`` model, because the store
  schema is owned by another section and may not exist yet.

The two halves are independent and can be used separately:

``paystack.client``
    A thin, dependency-light HTTP client for Paystack subaccounts, split groups,
    split transactions, refunds and balances. Secrets come from the environment.
    Every HTTP interaction goes through an injectable ``Transport``, so the whole
    client is testable with the network layer mocked and no network in the test
    suite.

``paystack.activation``
    A pure state machine for the vendor activation lifecycle. No I/O, no Django,
    no database. See ``docs/spec/APPENDIX_A2_ACTIVATION_STATE_MACHINE.md``.

Environment variables read by this package:

``PAYSTACK_SECRET_KEY``
    Required. The integration secret key. Never logged, never printed, never
    included in an exception message or a repr.
``PAYSTACK_BASE_URL``
    Optional. Defaults to ``https://api.paystack.co``. Point it at
    ``https://sandbox.api.paystack.co`` for test-key work; the live split test
    (Step E6) refuses to run against test keys.
"""

from .errors import (
    APIError,
    AuthenticationError,
    ConfigurationError,
    NotFoundError,
    PaystackError,
    RateLimitedError,
    TransportError,
    ValidationError,
    redact,
)
from .client import (
    HTTPResponse,
    PaystackClient,
    UrllibTransport,
    from_subunit,
    is_live_key,
    is_test_key,
    require_live_key,
    to_subunit,
)
from .activation import (
    Actor,
    Event,
    GuardFailed,
    IllegalTransition,
    Status,
    TransitionContext,
    TransitionResult,
    describe,
    is_legal_transition,
    legal_events,
    next_status,
    transition,
    try_transition,
)

__all__ = [
    "APIError",
    "AuthenticationError",
    "ConfigurationError",
    "HTTPResponse",
    "NotFoundError",
    "PaystackClient",
    "PaystackError",
    "RateLimitedError",
    "TransportError",
    "UrllibTransport",
    "ValidationError",
    "redact",
    "from_subunit",
    "is_live_key",
    "is_test_key",
    "require_live_key",
    "to_subunit",
    "Actor",
    "Event",
    "GuardFailed",
    "IllegalTransition",
    "Status",
    "TransitionContext",
    "TransitionResult",
    "describe",
    "is_legal_transition",
    "legal_events",
    "next_status",
    "transition",
    "try_transition",
]

__version__ = "1.0.0"