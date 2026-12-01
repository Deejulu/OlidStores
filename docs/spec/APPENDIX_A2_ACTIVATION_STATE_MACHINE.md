# SPEC APPENDIX A2 — Vendor Activation State Machine

**Status:** Specification. Authoritative for the activation lifecycle.
**Version:** 1.0 · **Effective:** 2026-10-01
**Executable form:** `paystack/activation.py` (pure module, no Django, no `Store`
import). This appendix and that module are the same state machine in two forms;
**if they ever disagree, the module wins** and this document is the bug.

---

## A2.0 The seven states

| State | Owner of the next move | Public? | Meaning |
| --- | --- | --- | --- |
| `draft` | Vendor | No | Application being completed. Not visible to anyone. |
| `submitted` | Admin (David) | No | Application in. Awaiting business review. |
| `approved` | Admin (David) | No | The **business** is approved. Awaiting payment account registration. |
| `payout_setup_pending` | Paystack | No | The Settlement Account has been submitted to the payment processor. Awaiting its answer. |
| `active` | — | **Yes** | Live. Shop is public, takes Orders. |
| `verification_failed` | Vendor | No | The processor rejected the Settlement Account. Correctable and re-submittable. |
| `suspended` | Vendor / Admin | No (but see A2.5) | Previously live, hidden from the public. Vendor's dashboard still loads. |

The happy path is:

```
draft ──submit──► submitted ──approve──► approved ──start_payout_setup──► payout_setup_pending
                                                                                    │
                                              paystack accepts ──────────────────┤
                                                                            ▼
                                                                          active
```

**Approval is a split responsibility, deliberately:**

- **David (the Platform admin) approves the BUSINESS.** This is a judgement about
  who you are: registration, legitimacy, whether you may trade.
- **Paystack verifies the BANK.** Creating the subaccount against your supplied
  settlement bank details *is* the bank verification step. There is no separate
  document-upload KYC round in version 1.0.
- **Paystack is the only thing that can move a shop out of
  `payout_setup_pending`**, in either direction. If Paystack is down, the shop
  waits. The Platform cannot approve its way out.

---

## A2.1 The diagram

```mermaid
stateDiagram-v2
    direction LR

    [*] --> draft

    draft --> submitted : SUBMIT / vendor

    submitted --> approved : APPROVE_BUSINESS / admin
    submitted --> draft : REJECT_BUSINESS / admin

    approved --> payout_setup_pending : START_PAYOUT_SETUP / admin

    payout_setup_pending --> active : PAYOUT_SETUP_SUCCEEDED / paystack
    payout_setup_pending --> verification_failed : PAYOUT_SETUP_FAILED / paystack

    verification_failed --> payout_setup_pending : RESUBMIT / vendor
    verification_failed --> submitted : REJECT_BUSINESS / admin

    active --> suspended : SUSPEND / admin
    suspended --> active : REINSTATE / admin

    note right of verification_failed
        Paystack rejected the Settlement Account.
        The business approval survives — only the bank
        step failed. RESUBMIT therefore retries the bank,
        it does NOT send the shop back to David.
    end note

    note right of suspended
        Public storefront 404s.
        Vendor's OWN dashboard still loads.
        Vendor keeps their StoreMembership
        and their dispute rights.
    end note
```

ASCII, for diffs:

```
                       SUBMIT
          draft ─────────────────────► submitted
            ▲                             │      │
            │                             │      │ REJECT_BUSINESS (admin)
            │ REJECT_BUSINESS (admin)      │      │ "business is not approvable"
            └─────────────────────────────┘      │
                                                   │ APPROVE_BUSINESS (admin)
                                                   ▼
                        payout_setup_pending  ◄── START_PAYOUT_SETUP (admin)
                          │       ▲
      PAYOUT_SETUP_SUCCEEDED│       │ START_PAYOUT_SETUP (admin)
      (paystack)            │       │
                    ┌───────┘       └──────────┐
                    ▼                          │ RESUBMIT (vendor, bank corrected)
                  active ──SUSPEND──► suspended │
                    ▲                  │
                    │ REINSTATE        │ (no outgoing edge other than REINSTATE)
                    └──────────────────┘

          payout_setup_pending ──PAYOUT_SETUP_FAILED (paystack)──► verification_failed
          verification_failed   ──REJECT_BUSINESS (admin)──────►  submitted
```

---

## A2.2 The transition table

`Actor` is who is permitted to fire the event. The module enforces it; this
column is the human-readable version.

| # | From | Event | To | Actor | Guard (must hold) | Why |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | `draft` | `SUBMIT` | `submitted` | Vendor | — | Vendor commits the application. |
| 2 | `submitted` | `APPROVE_BUSINESS` | `approved` | **Admin** | `reason` optional; admin only | David approves the business. |
| 3 | `submitted` | `REJECT_BUSINESS` | `draft` | **Admin** | `reason` **required, non-empty** | Rejection without a reason is not actionable for the vendor. |
| 4 | `approved` | `START_PAYOUT_SETUP` | `payout_setup_pending` | **Admin** | Bank details **must be present and complete** | Cannot ask Paystack to verify nothing. |
| 5 | `payout_setup_pending` | `PAYOUT_SETUP_SUCCEEDED` | `active` | **Paystack** | — | The processor accepted the Settlement Account. This is the only route to `active`. |
| 6 | `payout_setup_pending` | `PAYOUT_SETUP_FAILED` | `verification_failed` | **Paystack** | `reason` **required, non-empty** | The vendor must be told what to correct. A silent failure is a support ticket. |
| 7 | `verification_failed` | `RESUBMIT` | `payout_setup_pending` | **Vendor** | Corrected bank details **must be present and complete** | Business approval survives; retry the bank step only. |
| 8 | `verification_failed` | `REJECT_BUSINESS` | `submitted` | **Admin** | `reason` **required, non-empty** | Escape hatch for when the failure reveals a business-level problem (wrong entity, wrong registration), so David re-reviews. |
| 9 | `active` | `SUSPEND` | `suspended` | **Admin** | `reason` **required, non-empty** | A suspension without a reason cannot be contested. |
| 10 | `suspended` | `REINSTATE` | `active` | **Admin** | `payout_account_verified` **must still be true** | Do not restore a shop whose Settlement Account has lapsed or been closed at the processor. |
| 11 | `draft` | `WITHDRAW` | *(terminal)* | Vendor | — | Vendor abandons the application. Terminal outcome, not a state — see A2.4. Once `submitted`, the vendor's way out is a `REJECT_BUSINESS`, which returns the shop to `draft`. |

**That is the complete transition set: eleven edges over ten distinct events.**
`REJECT_BUSINESS` has two edges (from `submitted` and from `verification_failed`).
No other event, and no other edge, is legal.

### A2.2.1 Illegal transitions — the ones people get wrong

These are the specific mistakes this machine exists to prevent. Every one of them
must raise, not silently succeed:

| From | Event | Why it is illegal |
| --- | --- | --- |
| `draft` | `APPROVE_BUSINESS` | David cannot approve an application nobody submitted. |
| `draft` | `PAYOUT_SETUP_SUCCEEDED` | **The critical one.** Paystack cannot confirm a verification that was never started. This is what stops a forged webhook turning a draft shop live. |
| `active` | `PAYOUT_SETUP_SUCCEEDED` | Replay of a webhook that was already consumed. Idempotent no-op at the HTTP layer, illegal here. |
| `submitted` | `SUBMIT` | Double submission. |
| `active` | `SUBMIT` | A live shop does not re-apply. |
| `suspended` | `SUSPEND` | Already suspended. Idempotent at the view layer, illegal here. |
| `suspended` | `PAYOUT_SETUP_SUCCEEDED` | A suspended shop does not come live via a payment webhook. |
| `verification_failed` | `APPROVE_BUSINESS` | Skips the retry. David already approved the business; a second approval is a state confusion, not a no-op. |
| `verification_failed` | `SUBMIT` | Use `RESUBMIT`. `SUBMIT` would re-open the business review that already succeeded. |
| `approved` | `PAYOUT_SETUP_SUCCEEDED` | Paystack has not been asked yet. |
| `approved` | `APPROVE_BUSINESS` | Already approved. |
| any | any event fired by the wrong actor | E.g. a vendor firing `APPROVE_BUSINESS`. A vendor must not be able to approve themselves. |
| `draft` | `REINSTATE` | Never was live. |

---

## A2.3 What is allowed and blocked, per state

| State | Allowed | Blocked |
| --- | --- | --- |
| `draft` | Vendor edits the application. Vendor uploads documents. Vendor `SUBMIT`s. Vendor `WITHDRAW`s. | Any storefront rendering. Any `StoreMembership` grants that confer dashboard access. Any product becoming purchasable. Any charge. |
| `submitted` | David reads the application and approves or rejects. Vendor may still withdraw by withdrawing the record at admin level. | Vendor may not edit material terms while under review (without withdrawing). No storefront. No membership granted. |
| `approved` | David registers the Settlement Account with Paystack. Vendor may view their own application. | Still no storefront. Still no membership granted. Still no products purchasable. **Approved is not active.** |
| `payout_setup_pending` | The vendor sees a "we are verifying your payout account" screen. Paystack's webhook lands and is applied. | No storefront. Vendor cannot withdraw the details mid-flight without support. |
| `active` | Everything on the Shop's own URL. Orders. Dashboard. Directory listing **if** opted in. | **Everything on any other store's URL.** Any access to another vendor's data. Any listing in a cross-store product search (there is none). Vendor cannot change their own slug. |
| `verification_failed` | Vendor reads the failure reason. Vendor corrects bank details. Vendor `RESUBMIT`s. | No storefront, even though the business was approved. No Orders. The corrected details must not be shown anywhere public. |
| `suspended` | **The vendor's own dashboard still loads.** Order history, settlement balance, itemised deductions, dispute buttons. Vendor can read their StoreMembership. Vendor can `WITHDRAW`. | The public storefront returns **404**, not 403. No new Orders. No new charges. No directory listing. No new products becoming purchasable. Existing orders remain readable by the vendor. |

### A2.3.1 Why 404 and not 403 on a suspended shop

A suspended shop that returns 403 confirms to a competitor, or to a curious
customer, that the shop exists and is merely paused. 404 reveals nothing. Same
rule as wrong-store access — see Appendix A4.

---

## A2.4 `WITHDRAW` and the terminal outcome

`WITHDRAW` is modelled as a **terminal outcome, not an eighth state**, because a
withdrawn application is not a state a shop can leave. The function returns a
`TransitionResult` with `is_terminal=True`, `next_status=None`, and a
`WITHDRAWN` marker. Persisting that means archiving the record, not writing a
status the rest of the system would then have to special-case everywhere.

**The slug is not recycled on withdrawal.** Slugs are permanent and never
reissued (E1 §2.2, A1.7).

---

## A2.5 Suspended does not equal locked out

A suspended vendor keeps:

- their `StoreMembership` and therefore their dashboard;
- read access to their own Orders, Customers (name/phone/address only — never
  email, never platform-wide spend) and settlement balance;
- the ability to dispute an itemised refund or chargeback (Appendix A3);
- the ability to withdraw.

A suspended vendor loses:

- the public storefront (404);
- directory listing;
- the ability to take a new Order or create a new charge;
- the ability to make a Product purchasable.

---

## A2.6 Paystack is a third actor, and webhooks are untrusted

`PAYOUT_SETUP_SUCCEEDED` and `PAYOUT_SETUP_FAILED` are the only transitions
Paystack can cause. Two consequences the wiring must honour:

1. **Signature verification happens before the state machine is consulted.**
   A webhook that is not correctly signed never reaches `transition()`. The
   state machine is the second line of defence, not the first.
2. **Replay is illegal.** `active → PAYOUT_SETUP_SUCCEEDED` raises. The webhook
   endpoint must therefore be idempotent at the HTTP layer: if the reference has
   already been applied, return 200 without calling `transition()` a second time.
   This is not a style preference — it is what makes the double-delivery of a
   webhook harmless.

---

## A2.7 Interface the wiring expects

`paystack/activation.py` is deliberately Store-agnostic: it imports no Django
model and will not import `Store`, because the schema is owned elsewhere and may
not exist yet. The wiring layer supplies these and nothing more:

| Symbol | Kind | Purpose |
| --- | --- | --- |
| `Status` | `str`-valued `enum.Enum` | The seven states. |
| `Event` | `str`-valued `enum.Enum` | The ten events. |
| `Actor` | `str`-valued `enum.Enum` | `VENDOR`, `ADMIN`, `PAYSTACK`, `SYSTEM`. `SYSTEM` is accepted wherever `ADMIN` is; `VENDOR` is **never** accepted in place of `ADMIN` or `PAYSTACK`. |
| `TransitionContext` | frozen dataclass | `actor`, `reason`, `bank_details_supplied`, `payout_account_verified`. All defaulted. |
| `TransitionResult` | frozen dataclass | `previous_status`, `event`, `next_status`, `actor`, `reason`, `is_terminal`, `requires_reason`, `requires_bank_details`, `requires_verified_payout_account`, `error`; plus `.ok` and `.changed`. |
| `transition(status, event, context=None)` | function | Returns the result, or raises `IllegalTransition` / `WrongActor` / `GuardFailed`. |
| `try_transition(status, event, context=None)` | function | Never raises; returns `TransitionResult(error=...)`. For view code that must not 500. |
| `next_status(status, event, context=None)` | function | Just the next `Status`. Raises on a terminal result. |
| `is_legal_transition(status, event, actor=None)` | function | Shape-only check. Does **not** evaluate guards. |
| `legal_events(status)`, `legal_actors(status, event)` | functions | The machine queried as data. |
| `describe(status)` | function | Public/blocked text, the events legal from that status, and each event's actors and guards — for rendering the vendor's "what happens next" screen. |
| `EVENTS_FROM`, `EVENTS_TO`, `TRANSITIONS` | frozenset dicts / tuple | The machine's data, exported so tests enumerate exhaustively instead of hand-listing cases. |
| `TERMINAL_STATUS` | `str` constant | `"withdrawn"`. A marker, **not** a `Status` member. |
| `PAYOUT_SETUP_SUCCEEDED` bridge | `PaystackClient.verify_settlement_account()` | Returns a result whose `.ok` and `.reason` map directly onto the `PAYOUT_SETUP_*` events. Carries no `Store` knowledge. |

**Wiring contract for the owning section:**

```python
# 1. Resolve the shop.
# 2. Build the context from the real request:
#      SUBMIT / RESUBMIT / WITHDRAW        -> Actor.VENDOR
#      APPROVE_BUSINESS / REJECT_BUSINESS
#          / START_PAYOUT_SETUP / SUSPEND
#          / REINSTATE                     -> Actor.ADMIN
#      PAYOUT_SETUP_SUCCEEDED/_FAILED     -> Actor.PAYSTACK
#    reason comes from a required form field or the Paystack message
#    bank_details_supplied comes from "did the form validate"
#    payout_account_verified comes from a re-query of the processor on reinstate
# 3. result = activation.transition(shop.status, event, context)
# 4. shop.status = result.next_status ; shop.save(update_fields=['status'])
#    -- the machine never writes to the database. It decides, the caller persists.
# 5. For a terminal result, archive rather than write a status.
```

The machine does **not** know how `status` is stored, what the slug is, whether
the vendor has documents, or what Paystack's error codes mean. Translating
Paystack's failure payload into a `reason` string is the caller's job, and it is
the only judgement call in the wiring.

---

## A2.8 Open questions

**Q1 is now answered by the landed `stores` app (2026-09-30).**

| # | Question | Status | Answer / who owns it |
| --- | --- | --- | --- |
| Q1 | What is the exact `Store.status` field name and does it store these seven strings verbatim? | **CLOSED** | `stores.models.StoreStatus` (TextChoices) with exactly `draft`, `submitted`, `approved`, `payout_setup_pending`, `active`, `verification_failed`, `suspended`. `Store.status` defaults to `draft`, is `db_index=True`, and `stores.PUBLICLY_LISTABLE_STATUSES == {active}`. **The seven values match this machine exactly.** A2 owns the transitions; `StoreStatus` owns the values; a test should assert they never drift. |
| Q2 | Is `suspended` reversible only to `active`, or can a shop go `suspended` → `verification_failed` if the bank account lapses while suspended? | **OPEN** | Only `→ active`, and only via `REINSTATE` with a verified account. A lapsed account requires the admin to route it through support. `Store.payout_verified_at` and `Store.payout_verification_error` exist and are the natural inputs to that decision. |
| Q3 | Who is "the Platform admin"? | **OPEN** | Any superuser. This document does not constrain that. Note `StoreMembershipRole` also defines `manager` and `staff`; neither is an admin. |
| Q4 | Does `REINSTATE` require re-verification after a long suspension? | **OPEN** | No window in v1. The guard is "account still verified", full stop. |
| Q5 | Where is the failure `reason` stored? | **ANSWERED, partly** | `Store.payout_verification_error` (TextField) exists and is the natural home for the `PAYOUT_SETUP_FAILED` reason. A transition audit/event table still does not, so history is not kept — Q6 stands. |
| Q6 | Is there an activation event/audit table? | **OPEN** | Not yet. `OrderAuditLog` exists for orders only. Without it, "who suspended this shop and why" is unanswerable after the fact. |
| Q7 | Is there a `suspended_at` / `activated_at` pair? | **OPEN** | Not present. Out of scope of this machine, but note that `payout_verified_at` exists, so the pattern is established. |