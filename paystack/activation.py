"""The vendor activation state machine. Pure. No Django, no I/O, no database.

This module is the executable form of
``docs/spec/APPENDIX_A2_ACTIVATION_STATE_MACHINE.md``. If the two ever
disagree, this module wins and the document is the bug.

Why it exists as a pure module
------------------------------
The store schema is owned by another section and may not exist yet. This module
therefore:

* **does not import Django**;
* **does not import, reference or know about the ``Store`` model**;
* **does not import any app from this project**;
* **does no I/O** - it never reads the database, the environment, or the clock.

It is a decision function and nothing else. Persisting the decision is the
caller's job.

The interface the wiring expects
--------------------------------
The caller supplies three things and gets one answer back:

1. the shop's **current status** (:class:`Status`);
2. the **event** that just happened (:class:`Event`);
3. a :class:`TransitionContext` saying **who** fired it, any **reason** string,
   whether **bank details were supplied**, and whether the **payout account is
   still verified**.

It returns a :class:`TransitionResult` carrying the next status, or raises. It
never writes anything::

    from paystack import activation

    result = activation.transition(
        store.status,
        activation.Event.PAYOUT_SETUP_SUCCEEDED,
        activation.TransitionContext(actor=activation.Actor.PAYSTACK),
    )
    store.status = result.next_status
    store.save(update_fields=["status"])

For view code that must not raise a 500, use :func:`try_transition`, which
returns the error on the result instead of raising it.

The one judgement the caller must make
--------------------------------------
Translating a Paystack failure payload into a human ``reason``. The machine
requires a non-empty reason for ``PAYOUT_SETUP_FAILED`` because a silent
verification failure is a support ticket, not a state transition. Where that
reason comes from is the caller's problem; the client's
``verify_settlement_account()`` produces a ready-made one.
"""

from dataclasses import dataclass
from enum import Enum
from typing import FrozenSet, Optional

__all__ = [
    "ActivationError",
    "UnknownStatus",
    "UnknownEvent",
    "IllegalTransition",
    "WrongActor",
    "GuardFailed",
    "Status",
    "Event",
    "Actor",
    "TransitionContext",
    "TransitionResult",
    "transition",
    "try_transition",
    "next_status",
    "is_legal_transition",
    "legal_events",
    "legal_actors",
    "describe",
    "EVENTS_FROM",
    "EVENTS_TO",
    "TRANSITIONS",
    "TERMINAL_STATUS",
]


# --------------------------------------------------------------------------- #
# Errors
# --------------------------------------------------------------------------- #

class ActivationError(Exception):
    """Base class for every error this module raises."""


class UnknownStatus(ActivationError):
    """The current status is not a member of :class:`Status`."""


class UnknownEvent(ActivationError):
    """The event is not a member of :class:`Event`."""


class IllegalTransition(ActivationError):
    """This event is not legal from this status.

    Carries ``status`` and ``event``. Wrong-actor failures are raised as
    :class:`WrongActor`, which subclasses this, so ``except IllegalTransition``
    catches both.
    """

    def __init__(self, status, event, message=None):
        self.status = status
        self.event = event
        super().__init__(message or "{} is not legal from {}".format(_label(event), _label(status)))


class WrongActor(IllegalTransition):
    """The event is legal from this status but not for the actor who fired it."""

    def __init__(self, status, event, expected, actual):
        self.expected = expected
        self.actual = actual
        super().__init__(
            status,
            event,
            "{} may only be fired by {}, but {} fired it".format(
                _label(event), _expected_label(expected), _actor_label(actual)
            ),
        )


class GuardFailed(IllegalTransition):
    """The event is legal and the actor is right, but a guard did not hold.

    Carries the name of the guard that failed, so the caller can render a useful
    message instead of "something went wrong".
    """

    def __init__(self, status, event, guard, message=None):
        self.guard = guard
        super().__init__(status, event, message)


# --------------------------------------------------------------------------- #
# States, events, actors
# --------------------------------------------------------------------------- #

class Status(str, Enum):
    """The seven activation states.

    Str-valued so a status can be written straight to a ``CharField`` and
    compared against a string without conversion.
    """

    DRAFT = "draft"
    SUBMITTED = "submitted"
    APPROVED = "approved"
    PAYOUT_SETUP_PENDING = "payout_setup_pending"
    ACTIVE = "active"
    VERIFICATION_FAILED = "verification_failed"
    SUSPENDED = "suspended"


class Event(str, Enum):
    """The ten events. Eleven edges - ``REJECT_BUSINESS`` has two."""

    SUBMIT = "submit"
    APPROVE_BUSINESS = "approve_business"
    REJECT_BUSINESS = "reject_business"
    START_PAYOUT_SETUP = "start_payout_setup"
    PAYOUT_SETUP_SUCCEEDED = "payout_setup_succeeded"
    PAYOUT_SETUP_FAILED = "payout_setup_failed"
    RESUBMIT = "resubmit"
    SUSPEND = "suspend"
    REINSTATE = "reinstate"
    WITHDRAW = "withdraw"


class Actor(str, Enum):
    """Who fired an event.

    ``SYSTEM`` is accepted wherever ``ADMIN`` is, for scheduled or internal
    transitions. ``VENDOR`` is never accepted in place of ``ADMIN`` or
    ``PAYSTACK``: a vendor must not be able to approve themselves, and a vendor
    must not be able to fake a payment webhook.
    """

    VENDOR = "vendor"
    ADMIN = "admin"
    PAYSTACK = "paystack"
    SYSTEM = "system"


#: Not a state. Withdrawal is terminal and is not written to a status column;
#: the record is archived instead.
TERMINAL_STATUS = "withdrawn"


def _label(value):
    return value.value if isinstance(value, Enum) else str(value)


def _actor_label(value):
    return _label(value)


def _expected_label(actors):
    if not actors:
        return "an authorised actor"
    names = sorted(_label(a) for a in actors)
    if len(names) == 1:
        return "the " + names[0]
    return "one of " + ", ".join(names)


# --------------------------------------------------------------------------- #
# Guards
# --------------------------------------------------------------------------- #

REASON_REQUIRED = "reason_required"
BANK_DETAILS_REQUIRED = "bank_details_required"
PAYOUT_ACCOUNT_VERIFIED = "payout_account_verified"


# --------------------------------------------------------------------------- #
# Transition table
# --------------------------------------------------------------------------- #

@dataclass(frozen=True)
class _Edge:
    """One legal edge of the machine."""

    source: Status
    event: Event
    target: Optional[Status]
    actors: FrozenSet[Actor]
    guard: Optional[str] = None
    terminal: bool = False

    @property
    def key(self):
        return (self.source, self.event)


#: The whole machine. Eleven edges. This is the single source of truth; the
#: helpers below derive everything else from it.
TRANSITIONS = (
    _Edge(
        Status.DRAFT, Event.SUBMIT, Status.SUBMITTED,
        frozenset({Actor.VENDOR}),
    ),
    _Edge(
        Status.SUBMITTED, Event.APPROVE_BUSINESS, Status.APPROVED,
        frozenset({Actor.ADMIN, Actor.SYSTEM}),
    ),
    _Edge(
        Status.SUBMITTED, Event.REJECT_BUSINESS, Status.DRAFT,
        frozenset({Actor.ADMIN, Actor.SYSTEM}),
        guard=REASON_REQUIRED,
    ),
    _Edge(
        Status.APPROVED, Event.START_PAYOUT_SETUP, Status.PAYOUT_SETUP_PENDING,
        frozenset({Actor.ADMIN, Actor.SYSTEM}),
        guard=BANK_DETAILS_REQUIRED,
    ),
    _Edge(
        Status.PAYOUT_SETUP_PENDING, Event.PAYOUT_SETUP_SUCCEEDED, Status.ACTIVE,
        frozenset({Actor.PAYSTACK, Actor.SYSTEM}),
    ),
    _Edge(
        Status.PAYOUT_SETUP_PENDING, Event.PAYOUT_SETUP_FAILED, Status.VERIFICATION_FAILED,
        frozenset({Actor.PAYSTACK, Actor.SYSTEM}),
        guard=REASON_REQUIRED,
    ),
    _Edge(
        Status.VERIFICATION_FAILED, Event.RESUBMIT, Status.PAYOUT_SETUP_PENDING,
        frozenset({Actor.VENDOR}),
        guard=BANK_DETAILS_REQUIRED,
    ),
    _Edge(
        Status.VERIFICATION_FAILED, Event.REJECT_BUSINESS, Status.SUBMITTED,
        frozenset({Actor.ADMIN, Actor.SYSTEM}),
        guard=REASON_REQUIRED,
    ),
    _Edge(
        Status.ACTIVE, Event.SUSPEND, Status.SUSPENDED,
        frozenset({Actor.ADMIN, Actor.SYSTEM}),
        guard=REASON_REQUIRED,
    ),
    _Edge(
        Status.SUSPENDED, Event.REINSTATE, Status.ACTIVE,
        frozenset({Actor.ADMIN, Actor.SYSTEM}),
        guard=PAYOUT_ACCOUNT_VERIFIED,
    ),
    _Edge(
        Status.DRAFT, Event.WITHDRAW, None,
        frozenset({Actor.VENDOR}),
        terminal=True,
    ),
)

_INDEX = {edge.key: edge for edge in TRANSITIONS}

#: source status -> the events legal from it
EVENTS_FROM = {status: frozenset(e.event for e in TRANSITIONS if e.source is status)
               for status in Status}

#: target status -> the events that can land on it
EVENTS_TO = {status: frozenset(e.event for e in TRANSITIONS if e.target is status)
             for status in Status}


# --------------------------------------------------------------------------- #
# Inputs and outputs
# --------------------------------------------------------------------------- #

@dataclass(frozen=True)
class TransitionContext:
    """What the caller knows at the moment the event fires.

    Every field has a default, so ``TransitionContext()`` is valid; it just
    means "an admin, no reason, no bank details supplied".
    """

    actor: Actor = Actor.ADMIN
    reason: str = ""
    bank_details_supplied: bool = False
    payout_account_verified: bool = False

    def normalised_reason(self):
        return (self.reason or "").strip()


@dataclass(frozen=True)
class TransitionResult:
    """The outcome of a legal transition. This machine never persists it."""

    previous_status: Status
    event: Event
    next_status: Optional[Status]
    actor: Optional[Actor] = None
    reason: str = ""
    is_terminal: bool = False
    requires_reason: bool = False
    requires_bank_details: bool = False
    requires_verified_payout_account: bool = False
    error: Optional[str] = None

    @property
    def ok(self):
        return self.error is None

    @property
    def changed(self):
        """True when the status actually changes.

        False for a terminal result (the record is archived, its status is not
        overwritten with a value the rest of the system would have to
        special-case) and for any error.
        """
        return self.ok and not self.is_terminal and self.next_status is not None


# --------------------------------------------------------------------------- #
# Public state descriptions
# --------------------------------------------------------------------------- #

_DESCRIPTIONS = {
    Status.DRAFT: {
        "label": "Draft",
        "summary": "Application being completed. Not visible to anyone.",
        "public": False,
        "allowed": [
            "Vendor edits the application.",
            "Vendor uploads documents.",
            "Vendor SUBMITs, or WITHDRAWs.",
        ],
        "blocked": [
            "Any storefront rendering.",
            "Any dashboard access.",
            "Any product becoming purchasable.",
            "Any charge.",
        ],
        "owner": "vendor",
    },
    Status.SUBMITTED: {
        "label": "Submitted",
        "summary": "Application in. Awaiting business review.",
        "public": False,
        "allowed": [
            "David reads the application.",
            "David approves or rejects it.",
        ],
        "blocked": [
            "Vendor edits material terms while under review.",
            "Any storefront rendering.",
            "Any dashboard access.",
        ],
        "owner": "admin",
    },
    Status.APPROVED: {
        "label": "Approved",
        "summary": "The business is approved. Awaiting payment account registration.",
        "public": False,
        "allowed": [
            "David registers the Settlement Account with Paystack.",
            "Vendor views their own application.",
        ],
        "blocked": [
            "Any storefront rendering. Approved is NOT active.",
            "Any dashboard access.",
            "Any product becoming purchasable.",
        ],
        "owner": "admin",
    },
    Status.PAYOUT_SETUP_PENDING: {
        "label": "Payout setup pending",
        "summary": "The Settlement Account has been sent to Paystack. Awaiting its answer.",
        "public": False,
        "allowed": [
            "The vendor sees a 'verifying your payout account' screen.",
            "Paystack's webhook lands and is applied.",
        ],
        "blocked": [
            "Any storefront rendering.",
            "Any new Order or charge.",
            "Vendor changes the bank details mid-flight without support.",
        ],
        "owner": "paystack",
    },
    Status.ACTIVE: {
        "label": "Active",
        "summary": "Live. The shop is public and takes Orders.",
        "public": True,
        "allowed": [
            "Everything on the shop's own URL.",
            "Orders.",
            "The vendor dashboard.",
            "Directory listing, if the owner has opted in.",
        ],
        "blocked": [
            "Everything on any other shop's URL.",
            "Any access to another vendor's data.",
            "Changing the shop's slug.",
        ],
        "owner": "none",
    },
    Status.VERIFICATION_FAILED: {
        "label": "Verification failed",
        "summary": "Paystack rejected the Settlement Account. Correctable and re-submittable.",
        "public": False,
        "allowed": [
            "Vendor reads the failure reason.",
            "Vendor corrects the bank details.",
            "Vendor RESUBMITs.",
        ],
        "blocked": [
            "Any storefront rendering, even though the business was approved.",
            "Any Order or charge.",
            "The corrected details appearing anywhere public.",
        ],
        "owner": "vendor",
    },
    Status.SUSPENDED: {
        "label": "Suspended",
        "summary": "Previously live, now hidden from the public. The dashboard still loads.",
        "public": False,
        "allowed": [
            "The vendor's own dashboard still loads.",
            "Order history, settlement balance, itemised deductions.",
            "Disputing an itemised refund or chargeback.",
            "Withdrawing.",
        ],
        "blocked": [
            "The public storefront, which returns 404 and never 403.",
            "Directory listing.",
            "Any new Order or charge.",
            "Any product becoming purchasable.",
        ],
        "owner": "admin",
    },
}


def describe(status):
    """Return the allowed/blocked description of a status, for rendering.

    Includes the events legal from that status and, for each, who may fire it
    and which guards apply - so a caller can render "what happens next" without
    a second copy of this table.
    """
    resolved = _coerce_status(status)
    described = dict(_DESCRIPTIONS[resolved])
    described["status"] = resolved
    described["status_value"] = resolved.value
    described["events"] = sorted(legal_events(resolved), key=lambda e: e.value)
    described["transitions"] = [
        {
            "event": edge.event,
            "actors": sorted(edge.actors, key=lambda a: a.value),
            "guard": edge.guard,
            "terminal": edge.terminal,
        }
        for edge in TRANSITIONS
        if edge.source is resolved
    ]
    return described


# --------------------------------------------------------------------------- #
# Queries
# --------------------------------------------------------------------------- #

def legal_events(status):
    """The events legal from ``status``."""
    return EVENTS_FROM[_coerce_status(status)]


def legal_actors(status, event):
    """The actors permitted to fire ``event`` from ``status``.

    An empty frozenset means the transition is not legal here at all.
    """
    edge = _INDEX.get((_coerce_status(status), _coerce_event(event)))
    return edge.actors if edge else frozenset()


def is_legal_transition(status, event, actor=None):
    """True when ``event`` is legal from ``status`` (and, if given, for ``actor``).

    This checks the *shape* of the transition only. It does not evaluate guards,
    because guards depend on facts the machine cannot see.
    """
    edge = _INDEX.get((_coerce_status(status), _coerce_event(event)))
    if edge is None:
        return False
    if actor is None:
        return True
    return _coerce_actor(actor) in edge.actors


# --------------------------------------------------------------------------- #
# The transition function
# --------------------------------------------------------------------------- #

def transition(status, event, context=None):
    """Apply ``event`` to ``status``. Returns a :class:`TransitionResult`.

    Raises :class:`IllegalTransition` (or its subclass :class:`WrongActor` or
    :class:`GuardFailed`) when the transition is not permitted. ``context``
    defaults to an admin firing with no reason.
    """
    resolved_status = _coerce_status(status)
    resolved_event = _coerce_event(event)
    ctx = context or TransitionContext()
    if not isinstance(ctx, TransitionContext):
        raise TypeError("context must be a TransitionContext, got {!r}".format(type(ctx).__name__))

    edge = _INDEX.get((resolved_status, resolved_event))
    if edge is None:
        raise IllegalTransition(resolved_status, resolved_event)

    actor = ctx.actor
    if actor not in edge.actors:
        raise WrongActor(resolved_status, resolved_event, edge.actors, actor)

    reason = ctx.normalised_reason()
    if edge.guard == REASON_REQUIRED and not reason:
        raise GuardFailed(
            resolved_status, resolved_event, REASON_REQUIRED,
            "{} from {} requires a non-empty reason".format(
                _label(resolved_event), _label(resolved_status)
            ),
        )
    if edge.guard == BANK_DETAILS_REQUIRED and not ctx.bank_details_supplied:
        raise GuardFailed(
            resolved_status, resolved_event, BANK_DETAILS_REQUIRED,
            "{} from {} requires complete bank details to be supplied".format(
                _label(resolved_event), _label(resolved_status)
            ),
        )
    if edge.guard == PAYOUT_ACCOUNT_VERIFIED and not ctx.payout_account_verified:
        raise GuardFailed(
            resolved_status, resolved_event, PAYOUT_ACCOUNT_VERIFIED,
            "{} from {} requires the payout account to still be verified with "
            "the processor".format(_label(resolved_event), _label(resolved_status)),
        )

    return TransitionResult(
        previous_status=resolved_status,
        event=resolved_event,
        next_status=edge.target,
        actor=actor,
        reason=reason,
        is_terminal=edge.terminal,
        requires_reason=edge.guard == REASON_REQUIRED,
        requires_bank_details=edge.guard == BANK_DETAILS_REQUIRED,
        requires_verified_payout_account=edge.guard == PAYOUT_ACCOUNT_VERIFIED,
    )


def next_status(status, event, context=None):
    """Convenience wrapper returning just the next :class:`Status`.

    Raises on a terminal result, because there is no next status to return.
    """
    result = transition(status, event, context)
    if result.is_terminal or result.next_status is None:
        raise IllegalTransition(
            result.previous_status, result.event,
            "{} from {} is terminal and has no next status".format(
                _label(result.event), _label(result.previous_status)
            ),
        )
    return result.next_status


def try_transition(status, event, context=None):
    """Like :func:`transition`, but never raises.

    On failure, returns a :class:`TransitionResult` with ``ok`` False, the
    ``error`` message on ``next_status`` left ``None``. For view code that must
    render an error rather than return a 500.
    """
    try:
        return transition(status, event, context)
    except ActivationError as exc:
        resolved_status = getattr(exc, "status", None)
        resolved_event = getattr(exc, "event", None)
        return TransitionResult(
            previous_status=resolved_status if isinstance(resolved_status, Status) else None,
            event=resolved_event if isinstance(resolved_event, Event) else None,
            next_status=None,
            error=str(exc),
        )


# --------------------------------------------------------------------------- #
# Coercion
# --------------------------------------------------------------------------- #

def _coerce_status(value):
    if isinstance(value, Status):
        return value
    if isinstance(value, str):
        try:
            return Status(value.strip().lower())
        except ValueError:
            pass
    raise UnknownStatus("{!r} is not a valid activation status".format(value))


def _coerce_event(value):
    if isinstance(value, Event):
        return value
    if isinstance(value, str):
        try:
            return Event(value.strip().lower())
        except ValueError:
            pass
    raise UnknownEvent("{!r} is not a valid activation event".format(value))


def _coerce_actor(value):
    if isinstance(value, Actor):
        return value
    if isinstance(value, str):
        try:
            return Actor(value.strip().lower())
        except ValueError:
            pass
    raise ActivationError("{!r} is not a valid actor".format(value))