"""Exhaustive tests for the pure activation state machine.

Legal transitions are generated from ``TRANSITIONS`` so a new edge cannot be
added without its test. Illegal transitions are generated from the full
cartesian product of statuses and events, minus the legal ones, so an unlisted
illegal pair cannot slip through.

No Django, no database, no network, no clock.
"""

import ast
import unittest

from paystack import activation
from paystack.activation import (
    Actor,
    Event,
    GuardFailed,
    IllegalTransition,
    Status,
    TransitionContext,
    TransitionResult,
    WrongActor,
)


def context_for(edge, satisfied=True):
    """Build a context that satisfies every guard on ``edge``.

    With ``satisfied=False`` every guard flag is left unsatisfied, so a guard is
    proven to actually bite.
    """
    if satisfied:
        return TransitionContext(
            actor=next(iter(sorted(edge.actors, key=lambda a: a.value))),
            reason="test reason",
            bank_details_supplied=True,
            payout_account_verified=True,
        )
    return TransitionContext(
        actor=next(iter(sorted(edge.actors, key=lambda a: a.value))),
        reason="",
        bank_details_supplied=False,
        payout_account_verified=False,
    )


class MachineShapeTests(unittest.TestCase):
    """Structural invariants of the table itself."""

    def test_exactly_seven_statuses(self):
        self.assertEqual(len(Status), 7)
        self.assertEqual(
            {s.value for s in Status},
            {"draft", "submitted", "approved", "payout_setup_pending",
             "active", "verification_failed", "suspended"},
        )

    def test_exactly_ten_events(self):
        self.assertEqual(len(Event), 10)

    def test_exactly_eleven_edges(self):
        self.assertEqual(len(activation.TRANSITIONS), 11)

    def test_no_duplicate_edges(self):
        keys = [(e.source, e.event) for e in activation.TRANSITIONS]
        self.assertEqual(len(keys), len(set(keys)))

    def test_only_reject_business_has_two_edges(self):
        counted = {}
        for edge in activation.TRANSITIONS:
            counted[edge.event] = counted.get(edge.event, 0) + 1
        multi = {event: n for event, n in counted.items() if n > 1}
        self.assertEqual(multi, {Event.REJECT_BUSINESS: 2})

    def test_every_edge_has_at_least_one_actor(self):
        for edge in activation.TRANSITIONS:
            self.assertTrue(edge.actors, "edge {} -> {} has no actor".format(edge.source, edge.event))

    def test_vendor_is_never_an_actor_on_admin_or_paystack_edges(self):
        """A vendor must not be able to approve themselves or fake a webhook."""
        for edge in activation.TRANSITIONS:
            if edge.event in (
                Event.APPROVE_BUSINESS,
                Event.REJECT_BUSINESS,
                Event.START_PAYOUT_SETUP,
                Event.SUSPEND,
                Event.REINSTATE,
                Event.PAYOUT_SETUP_SUCCEEDED,
                Event.PAYOUT_SETUP_FAILED,
            ):
                self.assertNotIn(
                    Actor.VENDOR, edge.actors,
                    "{} must not be vendor-firable".format(edge.event),
                )

    def test_only_one_terminal_edge(self):
        terminal = [e for e in activation.TRANSITIONS if e.terminal]
        self.assertEqual(len(terminal), 1)
        self.assertEqual(terminal[0].source, Status.DRAFT)
        self.assertEqual(terminal[0].event, Event.WITHDRAW)

    def test_status_values_round_trip_as_strings(self):
        """A status must be writable straight to a CharField."""
        for status in Status:
            self.assertEqual(Status(status.value), status)
            self.assertIsInstance(status.value, str)

    def test_terminal_status_is_not_a_status_member(self):
        self.assertNotIn(activation.TERMINAL_STATUS, {s.value for s in Status})

    def test_events_from_and_to_cover_every_status(self):
        self.assertEqual(set(activation.EVENTS_FROM), set(Status))
        self.assertEqual(set(activation.EVENTS_TO), set(Status))

    def test_happy_path_is_connected(self):
        """draft -> ... -> active must be walkable end to end."""
        path = [
            (Event.SUBMIT, TransitionContext(actor=Actor.VENDOR)),
            (Event.APPROVE_BUSINESS, TransitionContext(actor=Actor.ADMIN)),
            (Event.START_PAYOUT_SETUP, TransitionContext(
                actor=Actor.ADMIN, bank_details_supplied=True)),
            (Event.PAYOUT_SETUP_SUCCEEDED, TransitionContext(actor=Actor.PAYSTACK)),
        ]
        current = Status.DRAFT
        for event, ctx in path:
            current = activation.next_status(current, event, ctx)
        self.assertEqual(current, Status.ACTIVE)


class LegalTransitionTests(unittest.TestCase):
    """Every legal edge, for every actor permitted to fire it."""

    def test_every_legal_edge_succeeds(self):
        for edge in activation.TRANSITIONS:
            with self.subTest(source=edge.source, event=edge.event):
                result = activation.transition(
                    edge.source, edge.event, context_for(edge, satisfied=True)
                )
                self.assertIsInstance(result, TransitionResult)
                self.assertTrue(result.ok)
                self.assertIsNone(result.error)
                self.assertEqual(result.previous_status, edge.source)
                self.assertEqual(result.event, edge.event)
                self.assertEqual(result.is_terminal, edge.terminal)

                if edge.terminal:
                    self.assertIsNone(result.next_status)
                    self.assertFalse(result.changed)
                else:
                    self.assertEqual(result.next_status, edge.target)
                    self.assertTrue(result.changed)

    def test_every_permitted_actor_is_accepted(self):
        for edge in activation.TRANSITIONS:
            for actor in sorted(edge.actors, key=lambda a: a.value):
                with self.subTest(source=edge.source, event=edge.event, actor=actor):
                    ctx = TransitionContext(
                        actor=actor,
                        reason="reason",
                        bank_details_supplied=True,
                        payout_account_verified=True,
                    )
                    result = activation.transition(edge.source, edge.event, ctx)
                    self.assertTrue(result.ok)
                    self.assertEqual(result.actor, actor)

    def test_system_is_accepted_wherever_admin_is(self):
        for edge in activation.TRANSITIONS:
            if Actor.ADMIN in edge.actors:
                with self.subTest(source=edge.source, event=edge.event):
                    ctx = TransitionContext(
                        actor=Actor.SYSTEM,
                        reason="reason",
                        bank_details_supplied=True,
                        payout_account_verified=True,
                    )
                    self.assertTrue(activation.transition(edge.source, edge.event, ctx).ok)

    def test_string_inputs_are_accepted(self):
        """Status and event may arrive from a CharField as plain strings."""
        result = activation.transition(
            "draft", "submit", TransitionContext(actor="vendor")
        )
        self.assertEqual(result.next_status, Status.SUBMITTED)

    def test_is_legal_transition_agrees_with_the_table(self):
        for status in Status:
            for event in Event:
                with self.subTest(status=status, event=event):
                    edge = activation._INDEX.get((status, event))
                    self.assertEqual(
                        activation.is_legal_transition(status, event),
                        edge is not None,
                    )

    def test_is_legal_transition_honours_the_actor(self):
        self.assertTrue(activation.is_legal_transition(Status.DRAFT, Event.SUBMIT, Actor.VENDOR))
        self.assertFalse(activation.is_legal_transition(Status.DRAFT, Event.SUBMIT, Actor.ADMIN))
        self.assertFalse(
            activation.is_legal_transition(
                Status.PAYOUT_SETUP_PENDING, Event.PAYOUT_SETUP_SUCCEEDED, Actor.VENDOR
            )
        )

    def test_next_status_helper_matches_transition(self):
        edge = activation._INDEX[(Status.DRAFT, Event.SUBMIT)]
        expected = activation.transition(
            edge.source, edge.event, context_for(edge)
        ).next_status
        self.assertEqual(
            activation.next_status(Status.DRAFT, Event.SUBMIT, context_for(edge)),
            expected,
        )

    def test_next_status_raises_on_a_terminal_result(self):
        with self.assertRaises(IllegalTransition):
            activation.next_status(Status.DRAFT, Event.WITHDRAW, TransitionContext(actor=Actor.VENDOR))


class IllegalTransitionTests(unittest.TestCase):
    """The full cartesian product minus the legal edges."""

    def _legal_pairs(self):
        return {(edge.source, edge.event) for edge in activation.TRANSITIONS}

    def test_illegal_pairs_raise_illegal_transition(self):
        legal = self._legal_pairs()
        checked = 0
        for status in Status:
            for event in Event:
                if (status, event) in legal:
                    continue
                checked += 1
                with self.subTest(status=status, event=event):
                    with self.assertRaises(IllegalTransition):
                        activation.transition(
                            status, event,
                            TransitionContext(
                                actor=Actor.ADMIN,
                                reason="reason",
                                bank_details_supplied=True,
                                payout_account_verified=True,
                            ),
                        )
        self.assertEqual(checked, len(Status) * len(Event) - len(legal))

    def test_wrong_actor_raises_wrong_actor(self):
        for edge in activation.TRANSITIONS:
            wrong_actors = set(Actor) - set(edge.actors)
            for actor in sorted(wrong_actors, key=lambda a: a.value):
                with self.subTest(source=edge.source, event=edge.event, actor=actor):
                    with self.assertRaises(WrongActor) as caught:
                        activation.transition(
                            edge.source, edge.event,
                            TransitionContext(
                                actor=actor,
                                reason="reason",
                                bank_details_supplied=True,
                                payout_account_verified=True,
                            ),
                        )
                    self.assertEqual(caught.exception.expected, edge.actors)
                    self.assertEqual(caught.exception.actual, actor)

    def test_wrong_actor_is_catchable_as_illegal_transition(self):
        """Callers should be able to write one except clause."""
        with self.assertRaises(IllegalTransition):
            activation.transition(
                Status.DRAFT, Event.SUBMIT, TransitionContext(actor=Actor.ADMIN)
            )

    def test_the_dangerous_ones_are_illegal(self):
        """The specific mistakes this machine exists to prevent."""
        dangerous = [
            # A forged webhook must not be able to take a draft shop live.
            (Status.DRAFT, Event.PAYOUT_SETUP_SUCCEEDED),
            (Status.SUBMITTED, Event.PAYOUT_SETUP_SUCCEEDED),
            (Status.APPROVED, Event.PAYOUT_SETUP_SUCCEEDED),
            (Status.VERIFICATION_FAILED, Event.PAYOUT_SETUP_SUCCEEDED),
            (Status.SUSPENDED, Event.PAYOUT_SETUP_SUCCEEDED),
            # Replay of a consumed webhook.
            (Status.ACTIVE, Event.PAYOUT_SETUP_SUCCEEDED),
            # David cannot approve an application nobody submitted.
            (Status.DRAFT, Event.APPROVE_BUSINESS),
            # Already approved.
            (Status.APPROVED, Event.APPROVE_BUSINESS),
            # A suspended shop does not come back via a payment webhook.
            (Status.SUSPENDED, Event.PAYOUT_SETUP_SUCCEEDED),
            # A live shop does not re-apply.
            (Status.ACTIVE, Event.SUBMIT),
            # Double submission.
            (Status.SUBMITTED, Event.SUBMIT),
            # Already suspended.
            (Status.SUSPENDED, Event.SUSPEND),
            # Never was live.
            (Status.DRAFT, Event.REINSTATE),
            # Skips the retry: use RESUBMIT, not APPROVE_BUSINESS.
            (Status.VERIFICATION_FAILED, Event.APPROVE_BUSINESS),
            # RESUBMIT is only for verification_failed.
            (Status.DRAFT, Event.RESUBMIT),
            (Status.SUBMITTED, Event.RESUBMIT),
            (Status.APPROVED, Event.RESUBMIT),
            (Status.PAYOUT_SETUP_PENDING, Event.RESUBMIT),
            (Status.ACTIVE, Event.RESUBMIT),
            (Status.SUSPENDED, Event.RESUBMIT),
            # SUBMIT would re-open a business review that already succeeded.
            (Status.VERIFICATION_FAILED, Event.SUBMIT),
            # Paystack cannot fail a verification that was never started.
            (Status.DRAFT, Event.PAYOUT_SETUP_FAILED),
            (Status.APPROVED, Event.PAYOUT_SETUP_FAILED),
            # A suspended shop cannot be suspended again, nor re-instated by Paystack.
            (Status.SUSPENDED, Event.SUSPEND),
        ]
        for status, event in dangerous:
            with self.subTest(status=status, event=event):
                self.assertFalse(activation.is_legal_transition(status, event))
                with self.assertRaises(IllegalTransition):
                    activation.transition(
                        status, event,
                        TransitionContext(
                            actor=Actor.ADMIN,
                            reason="reason",
                            bank_details_supplied=True,
                            payout_account_verified=True,
                        ),
                    )


class GuardTests(unittest.TestCase):
    """Each guard, proven to bite and proven to pass."""

    def _guarded_edges(self, guard_name):
        return [e for e in activation.TRANSITIONS if e.guard == guard_name]

    def test_reason_required_edges(self):
        edges = self._guarded_edges(activation.REASON_REQUIRED)
        self.assertEqual(len(edges), 4)
        self.assertEqual(
            {(e.source, e.event) for e in edges},
            {
                (Status.SUBMITTED, Event.REJECT_BUSINESS),
                (Status.PAYOUT_SETUP_PENDING, Event.PAYOUT_SETUP_FAILED),
                (Status.VERIFICATION_FAILED, Event.REJECT_BUSINESS),
                (Status.ACTIVE, Event.SUSPEND),
            },
        )

    def test_bank_details_required_edges(self):
        edges = self._guarded_edges(activation.BANK_DETAILS_REQUIRED)
        self.assertEqual(len(edges), 2)
        self.assertEqual(
            {(e.source, e.event) for e in edges},
            {
                (Status.APPROVED, Event.START_PAYOUT_SETUP),
                (Status.VERIFICATION_FAILED, Event.RESUBMIT),
            },
        )

    def test_payout_account_verified_edges(self):
        edges = self._guarded_edges(activation.PAYOUT_ACCOUNT_VERIFIED)
        self.assertEqual(len(edges), 1)
        self.assertEqual((edges[0].source, edges[0].event), (Status.SUSPENDED, Event.REINSTATE))

    def test_every_guarded_edge_fails_without_its_guard(self):
        for edge in activation.TRANSITIONS:
            if edge.guard is None:
                continue
            with self.subTest(source=edge.source, event=edge.event, guard=edge.guard):
                with self.assertRaises(GuardFailed) as caught:
                    activation.transition(
                        edge.source, edge.event, context_for(edge, satisfied=False)
                    )
                self.assertEqual(caught.exception.guard, edge.guard)
                self.assertIsInstance(caught.exception, IllegalTransition)

    def test_blank_and_whitespace_reasons_are_rejected(self):
        for bad in ("", "   ", "\n", "\t  "):
            with self.subTest(reason=repr(bad)):
                with self.assertRaises(GuardFailed):
                    activation.transition(
                        Status.ACTIVE, Event.SUSPEND,
                        TransitionContext(actor=Actor.ADMIN, reason=bad),
                    )

    def test_reason_is_normalised_onto_the_result(self):
        result = activation.transition(
            Status.ACTIVE, Event.SUSPEND,
            TransitionContext(actor=Actor.ADMIN, reason="  policy breach  "),
        )
        self.assertEqual(result.reason, "policy breach")
        self.assertTrue(result.requires_reason)

    def test_unguarded_edges_pass_with_no_context_at_all(self):
        """A default context must not break the un-guarded edges."""
        for edge in activation.TRANSITIONS:
            if edge.guard is not None:
                continue
            with self.subTest(source=edge.source, event=edge.event):
                ctx = TransitionContext(actor=next(iter(edge.actors)))
                result = activation.transition(edge.source, edge.event, ctx)
                self.assertTrue(result.ok)

    def test_guards_are_reported_on_the_result_when_satisfied(self):
        result = activation.transition(
            Status.VERIFICATION_FAILED, Event.RESUBMIT,
            TransitionContext(actor=Actor.VENDOR, bank_details_supplied=True),
        )
        self.assertTrue(result.requires_bank_details)
        self.assertFalse(result.requires_reason)
        self.assertFalse(result.requires_verified_payout_account)
        self.assertEqual(result.next_status, Status.PAYOUT_SETUP_PENDING)


class CoercionTests(unittest.TestCase):
    def test_unknown_status_raises(self):
        with self.assertRaises(activation.UnknownStatus):
            activation.transition("live", Event.SUBMIT)

    def test_unknown_event_raises(self):
        with self.assertRaises(activation.UnknownEvent):
            activation.transition(Status.DRAFT, "activate")

    def test_unknown_actor_raises(self):
        with self.assertRaises(activation.ActivationError):
            activation.transition(
                Status.DRAFT, Event.SUBMIT, TransitionContext(actor="superuser")
            )

    def test_bad_context_type_raises_type_error(self):
        with self.assertRaises(TypeError):
            activation.transition(Status.DRAFT, Event.SUBMIT, context={"actor": "vendor"})

    def test_try_transition_never_raises_on_illegal(self):
        result = activation.try_transition(Status.DRAFT, Event.SUSPEND)
        self.assertFalse(result.ok)
        self.assertIsNotNone(result.error)
        self.assertIsNone(result.next_status)
        self.assertFalse(result.changed)

    def test_try_transition_never_raises_on_guard_failure(self):
        result = activation.try_transition(
            Status.ACTIVE, Event.SUSPEND, TransitionContext(actor=Actor.ADMIN, reason="")
        )
        self.assertFalse(result.ok)
        self.assertIn("reason", result.error)

    def test_try_transition_never_raises_on_unknown_input(self):
        for bad in ("live", None, 42):
            with self.subTest(value=bad):
                self.assertFalse(activation.try_transition(bad, Event.SUBMIT).ok)

    def test_try_transition_succeeds_on_a_legal_edge(self):
        result = activation.try_transition(
            Status.DRAFT, Event.SUBMIT, TransitionContext(actor=Actor.VENDOR)
        )
        self.assertTrue(result.ok)
        self.assertEqual(result.next_status, Status.SUBMITTED)


class DescriptionTests(unittest.TestCase):
    def test_describe_covers_every_status(self):
        for status in Status:
            with self.subTest(status=status):
                described = activation.describe(status)
                self.assertEqual(described["status"], status)
                self.assertEqual(described["status_value"], status.value)
                self.assertTrue(described["label"])
                self.assertTrue(described["summary"])
                self.assertIsInstance(described["allowed"], list)
                self.assertIsInstance(described["blocked"], list)
                self.assertTrue(described["allowed"])
                self.assertTrue(described["blocked"])
                self.assertIn("owner", described)

    def test_only_active_is_public(self):
        public = {s for s in Status if activation.describe(s)["public"]}
        self.assertEqual(public, {Status.ACTIVE})

    def test_describe_events_match_the_table(self):
        for status in Status:
            with self.subTest(status=status):
                described = activation.describe(status)
                self.assertEqual(set(described["events"]), set(activation.legal_events(status)))
                self.assertEqual(
                    {t["event"] for t in described["transitions"]},
                    set(activation.legal_events(status)),
                )

    def test_legal_events_and_actors_agree(self):
        for status in Status:
            for event in Event:
                expected = activation._INDEX[(status, event)].actors if (status, event) in activation._INDEX else frozenset()
                with self.subTest(status=status, event=event):
                    self.assertEqual(activation.legal_actors(status, event), expected)


class IsolationTests(unittest.TestCase):
    """The module must stay free of Django and of the Store model.

    These assert on the parsed **imports and attribute references**, not on the
    raw source text. The module's docstrings are allowed - and expected - to
    *mention* Django and ``Store`` in order to explain why it does not use them.
    """

    @staticmethod
    def _tree():
        with open(activation.__file__, encoding="utf-8") as handle:
            return ast.parse(handle.read(), filename=activation.__file__)

    @staticmethod
    def _imported_root_modules(tree):
        roots = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    roots.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                if node.level == 0 and node.module:
                    roots.add(node.module.split(".")[0])
        return roots

    def test_module_imports_only_the_standard_library(self):
        roots = self._imported_root_modules(self._tree())
        self.assertEqual(
            roots,
            {"dataclasses", "enum", "typing"},
            "activation.py must import only the standard library, got {}".format(sorted(roots)),
        )

    def test_module_does_not_import_django(self):
        self.assertNotIn("django", self._imported_root_modules(self._tree()))

    def test_module_does_not_import_any_app_from_this_project(self):
        forbidden = {"store", "stores", "shops", "products", "orders", "users",
                     "core", "paystack"}
        roots = self._imported_root_modules(self._tree())
        self.assertEqual(roots & forbidden, set())

    def test_module_never_reads_a_model_field(self):
        """No ``Model.objects`` / ``Model.objects.filter`` style access at all."""
        tree = self._tree()
        offenders = [
            node.attr
            for node in ast.walk(tree)
            if isinstance(node, ast.Attribute) and node.attr == "objects"
        ]
        self.assertEqual(offenders, [])

    def test_activation_result_is_immutable(self):
        result = activation.transition(
            Status.DRAFT, Event.SUBMIT, TransitionContext(actor=Actor.VENDOR)
        )
        with self.assertRaises(Exception):
            result.next_status = Status.ACTIVE

    def test_transition_context_is_immutable(self):
        with self.assertRaises(Exception):
            TransitionContext(actor=Actor.VENDOR).actor = Actor.ADMIN


if __name__ == "__main__":
    unittest.main()