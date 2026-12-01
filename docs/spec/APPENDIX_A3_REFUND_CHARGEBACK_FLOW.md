# SPEC APPENDIX A3 — Refund and Chargeback Flow

**Status:** Specification. Authoritative for refunds, chargebacks and the
settlement ledger.
**Version:** 1.0 · **Effective:** 2026-10-01

---

## A3.0 The premise

> **A dispute is always between ONE shop and that shop's customer.**

Under this model there is no cross-vendor arbitrage, and this is structural, not
a policy setting:

- A Customer can only ever hold a cart from **one** store (`Cart.store` is
  binding and immutable — A1.5).
- A checkout produces **one** charge covering **one** vendor.
- One charge is **one** `Order`, because `PaymentTransaction.order` is a single
  `ForeignKey` and not a many-to-many.
- Therefore **one dispute involves exactly one store and exactly one customer.**
  There is no path by which a chargeback can implicate two vendors, and no path
  by which the platform's exposure to Vendor A can be settled out of Vendor B's
  money except the explicit, itemised ledger entry in A3.5 — which is a
  *recovery*, not an *arbitrage*.

### A3.0.1 The normal case, stated plainly

A customer returning **one item** from a shop's order, **after the money has
already moved to the vendor's bank account**, is the **normal case**. It is not
an edge case, not a rare event, and not something the design can defer.

Everything below is built around that sentence. In particular: there is no
reserve to draw from (v1), no delayed payout to intercept (v1), and no automated
clawback to rely on (v1). The **only** recovery mechanism is an explicit ledger
entry against the next settlement, and that balance is permitted to go negative.

---

## A3.1 The flow

```mermaid
flowchart TD
    C["Customer"] -->|raises issue in app| S0{"Which kind?"}
    S0 -->|wants money back| R["REFUND REQUEST<br/>(Customer)"]
    S0 -->|issuer disputes the charge| CB["CHARGEBACK<br/>(Card issuer / bank,<br/>raised out of band)"]

    subgraph SCOPE["A3.2 — Scope resolution. One shop. Always."]
        SC["Resolve order<br/>→ order.store = THE shop<br/>→ order.store_id = the vendor"]
    end

    R --> SC
    CB --> SC

    subgraph DECIDE["A3.3 — Platform decision. Merchant of record decides."]
        E{"Platform reviews:<br/>evidence, photos,<br/>tracking, vendor response"}
        E -->|goods not received| AP
        E -->|wrong / damaged item| PR
        E -->|goods fine, customer changed mind| MR
        E -->|no entitlement| DJ
    end

    E --> AP["APPROVE — full or partial"]
    E --> PR["PARTIAL — line-item value,<br/>NOT the whole order total"]
    E --> MR["MINOR GOODWILL — capped,<br/>explicitly itemised"]
    E --> DJ["DENY — reasons given,<br/>vendor notified either way"]

    AP --> LED
    PR --> LED
    MR --> LED

    subgraph ISSUER["A3.4 — What actually happens at the processor"]
        ISS{"Has the money<br/>already SETTLED to<br/>the vendor's bank?"}
        ISS -->|"NO — still in the<br/>main account"| UNSET["Normal refund.<br/>Unwinding the split.<br/>Clean."]
        ISS -->|"YES — the normal case"| SET["REFUND AGAINST A<br/>SETTLED TRANSACTION.<br/>⚠ THIS IS THE OPEN<br/>UNKNOWN. See A3.6." ]
    end

    LED["Ledger impact — A3.5"] --> ISS

    CB --> CBSTATE{"Platform absorbs<br/>the chargeback FIRST<br/>(merchant of record,<br/>E1 §3.3)"}
    CBSTATE --> LED

    LED --> BAL

    subgraph BAL["A3.5 — Ledger impact on the vendor"]
        DEB["settlement.balance -= refund / chargeback"]
        NEG["⚠ balance is PERMITTED<br/>TO GO NEGATIVE<br/>NO reserve · NO delayed payout<br/>NO automated clawback"]
        CARRY["carried forward,<br/>deducted from each<br/>subsequent settlement<br/>until it reaches zero"]
        DEB --> NEG --> CARRY
    end

    CARRY --> DASH["A3.7 — What the vendor sees"]
    DJ --> DASH

    style SET fill:#ffe0e0,stroke:#c00,stroke-width:3px
    style NEG fill:#fff0d0,stroke:#d80,stroke-width:3px
```

ASCII, for diffs:

```
  Customer                Platform (merchant of record)        Paystack          Vendor
     |                            |                              |                |
     |--- refund request -------->|                              |                |
     |                            | resolve order.store            |                |
     |                            |  => EXACTLY ONE SHOP           |                |
     |                            |                              |                |
     |                            |--- decide --------------------|                |
     |                            |   approve / partial / minor / deny            |
     |                            |                              |                |
     |                            |--- ledger entry --------------|                |
     |                            |   balance -= amount           |                |
     |                            |                              |                |
     |                            |--- refund? ------------------>|                |
     |                            |                              |                |
     |                            |        has it SETTLED?        |                |
     |                            |         /            \       |                |
     |                            |       NO               YES <--+-- normal case |
     |                            |        |                 |                   |
     |                            |   clean unwind    ⚠ THE OPEN UNKNOWN               |
     |                            |
     |                            |   balance may go NEGATIVE ------------------>  |
     |                            |   carried forward until zero              |
     |<---- receipt / notice -----|<----------- itemised -----------------------|
```

---

## A3.2 Scope resolution — one shop, always

Before anything else happens, the flow resolves the owning shop from the **order**,
never from the URL, never from the request, never from a form field:

```
shop = order.store          # the vendor this money belongs to
```

There is no second shop. If a refund request arrives with an order id that does
not belong to the shop in the URL, the response is **404**, not 403, and no
refund is created (A4 rule 1).

---

## A3.3 Platform decision

The Platform decides. It does not need the vendor's consent to refund a Customer,
because the Platform is the merchant of record and carries the customer-facing
liability. The vendor is **notified in every outcome**, including a denial —
silence is not an acceptable outcome for either party.

| Outcome | Meaning | Ledger amount |
| --- | --- | --- |
| `approve_full` | Goods not received, or order unfulfillable. | Full `goods_value` refunded, plus the Delivery Fee. |
| `approve_partial` | Some items returned, wrong, damaged, or short. | **Line-item value only.** Not the order total, not a round number, not "whatever the customer says". |
| `minor_goodwill` | Goods fine, customer changed their mind, and the Platform chooses to keep the relationship. | Capped and **explicitly itemised** as goodwill, with its own reason. Never folded into a refund. |
| `deny` | No entitlement under E1 §6 or E1 §11. | Nothing. Reasons recorded. Vendor notified. Customer told. |

### A3.3.1 Partial refunds compute on goods value, and the split is what gets unwound

A partial refund is expressed against **goods value**, and the platform's own
Commission on the returned lines is reversed with it. The Delivery Fee is
**not** returned on a partial refund (the goods partly travelled and were partly
delivered) and is returned in full on `approve_full` (nothing was delivered).

That is the fair split, and it is the reason the refund has to be computed
carefully: the vendor's ledger entry is the vendor's share of the returned goods
value, and the platform's reversal is its Commission on the same lines. The
platform does not absorb a refund out of the Delivery Fee, because in a partial
refund the Delivery Fee was genuinely earned by delivering.

---

## A3.4 What happens at the processor — and the one open unknown

The **Platform is the merchant of record**, so the processor transaction, the
receipt, the refund and the chargeback are all the Platform's. The vendor is a
beneficiary of a split, not a party to the charge.

The flow splits on a single question:

> **Has the money already settled to the vendor's bank account?**

**Case 1 — NOT yet settled.** The money is still in the Platform's main account.
A refund is an ordinary unwind of the split. This case is easy and is not
interesting.

**Case 2 — ALREADY SETTLED. This is the normal case.** The money has moved to
the vendor's bank account and a refund must still be issued. A Customer returning
one item from a three-week-old order lands here, every time.

Under this model, Case 2 is **not one problem among many. It is the problem.**
Everything else in the flow — the decision, the notice, the ledger entry, the
negative balance — exists to handle Case 2.

The open question is: **can Paystack issue a partial refund against a transaction
whose split has already settled, and what is the vendor's subaccount left with?**
The three possible outcomes, and what each implies operationally:

| Outcome | What happens to the vendor's subaccount | Operational implication |
| --- | --- | --- |
| **Paystack debits the vendor's subaccount directly** | The vendor's settled money is clawed back by the processor, silently, without the platform's ledger entry. | **Worst case, and it contradicts E1 §5.3.5.** The platform would have an *unannounced automated clawback*, performed by Paystack rather than by us, invisible on the vendor's dashboard, and the vendor's own bank statement would move money the vendor never authorised. If this is what Paystack does, `paystack/activation.py` and the ledger design must change: the platform must pre-authorise subaccount debits at onboarding, and the vendor dashboard must show processor-initiated debits as a first-class ledger entry. |
| **Paystack debits the PLATFORM's main account instead** | The vendor's subaccount is untouched. The platform eats the cash and recovers it via the ledger entry. | **This is the behaviour the design assumes.** E1 §5.3.5's "no automated clawback" is true, and A3.5 is the whole recovery mechanism. The vendor's bank statement is stable. The platform carries the cash-flow exposure on the negative balance. |
| **Paystack refuses the partial refund on a settled transaction** | The vendor's subaccount is untouched. The platform refunds from its own funds as a goodwill/credit decision. | Also survivable, but it means the platform funds every refund out of pocket and the ledger entry on the vendor is a pure accounting entry with no cash behind it. The vendor dashboard must still show it, or the balance and the bank statement diverge. |

**This is not resolved by assumption. It is being resolved by the live test in
Appendix A5 / the P0-a split test, which is a GATE.** Until that test runs and
its answer for question (c) is recorded, the platform must:

1. **Not advertise a vendor-facing guarantee about what happens to a settled
   transaction.** E1 §5.3.5 states the platform's intent (no automated clawback),
   not a verified statement about processor behaviour.
2. **Treat the vendor's subaccount balance and the vendor's ledger balance as two
   separate numbers** on the dashboard, and never present one as the other.
3. **Record the answer as a specification amendment** the moment it is known,
   because it changes the wording of the Vendor Terms of Service.

---

## A3.5 Ledger impact — where the balance goes negative

```
                       ┌──────────────────────────────┐
                       │  vendor settlement balance   │   <- MAY GO NEGATIVE
                       └──────────────────────────────┘
                                     ▲
   every settlement  ────────────────┤  +
   refund            ────────────────┤  -
   chargeback        ────────────────┤  -
   commission        ────────────────┤  -
   goodwill          ────────────────┤  -
```

### A3.5.1 The negative-balance rule

1. A refund or a chargeback **reduces the next settlement balance**.
2. If the deductions **exceed** the amount otherwise payable in that settlement,
   the balance is **negative**. It is not floored at zero.
3. The platform **does not absorb the excess**, does not wait for the balance to
   recover before applying a further deduction, and does not write it off.
4. The negative balance is **carried forward** and deducted from each subsequent
   settlement until it reaches zero.
5. **The vendor keeps trading.** The Shop is **not** suspended automatically for a
   negative balance. Suspension for non-payment requires 14 days' notice (E1
   §8.2).
6. There is **no reserve** to absorb the first deduction, **no delayed payout**
   whose tail could be intercepted, and **no automated clawback** to fall back on
   (v1). This ledger entry is the only mechanism.
7. Every entry is **itemised** on the vendor's dashboard with the order, the
   amount, the reason and the date (E1 §5.4.6). The vendor can dispute an entry
   within 30 days; a disputed entry is flagged, not removed.

### A3.5.2 What the ledger does NOT do

| Not in v1 | Why it matters here |
| --- | --- |
| **Reserve** | There is no withheld percentage to absorb the first chargeback. The negative balance is immediate. |
| **Delayed payout** | There is no clearing window whose tail could be caught before the money moved. |
| **Automated clawback** | Recovery is an *explicit* entry the platform writes, on a schedule it controls, not a debit the processor performs behind the scenes. If Paystack turns out to do this itself, that is a contradiction to resolve — see A3.4. |
| **Cross-vendor netting** | The platform never recovers Vendor A's chargeback out of Vendor B's settlement. It carries the balance itself (A3.0). |

---

## A3.6 Chargeback — the same shape, but the platform is out of pocket first

```
  Card issuer / bank
        │
        │  chargeback raised against a charge that already settled
        ▼
  ┌───────────────────────────────────────────────────────────┐
  │  PLATFORM absorbs it. E1 §3.3 — the Platform is merchant  │
  │  of record and bears the chargeback. The issuer does not  │
  │  pursue the vendor; it pursues the Platform.              │
  └───────────────────────────────────────────────────────────┘
        │  cash impact: negative, on the Platform, immediately
        ▼
  ┌───────────────────────────────────────────────────────────┐
  │  RECOVERY: settlement.balance -= chargeback  (A3.5)        │
  │  From here it is identical to a refund.                     │
  └───────────────────────────────────────────────────────────┘
```

A chargeback is a refund in every respect **after** the point at which the
Platform takes the hit. The difference is only in who initiates and in the fact
that the cash is gone before the ledger entry is written.

---

## A3.7 What the vendor sees on their dashboard

This is a specification, not an implementation sketch. The vendor's dashboard
must show, without further navigation:

| Element | Requirement |
| --- | --- |
| **Settlement balance** | Current balance, including **a negative value rendered as negative**, with no "0.00" floor and no euphemism such as "on hold". |
| **Balance explanation** | A plain sentence when the balance is negative: *this order was refunded on <date>; the amount has been deducted from your settlement and will be recovered from future sales.* |
| **Itemised deductions list** | One row per entry: order number, order date, type (`refund` / `chargeback` / `commission` / `goodwill`), amount, reason, date applied. |
| **Status per entry** | `applied`, or `disputed` when the vendor has contested it. Never silently removed. |
| **Dispute control** | A per-entry dispute action, 30-day window, with a visible outcome. |
| **Running total** | Balance as a sum of every entry, so the vendor can reconcile it. The dashboard must be able to prove its own arithmetic. |
| **Order context** | Every deduction links to the order, so the vendor sees the item that was returned. |
| **Customer identity** | Order-scoped only: name, delivery phone, delivery address. **Never** the customer's email, never the customer's account history, **never their total platform spend**. |
| **Processor debits** | If the processor debits the subaccount directly (A3.4 outcome 1), it appears here as a distinct entry type. Until that outcome is ruled out, this row is a placeholder, not a live feature. |
| **The hold itself** | A visible notice while a refund is under decision, so the vendor is not surprised by a later balance change. |

### A3.7.1 What the vendor must NOT see

- Any other vendor's orders, customers, refunds or chargebacks.
- A customer's total spend across the Platform. A vendor sees **this order** and
  **nothing else** about that Customer.
- A second shop's branding around any of it. The dashboard is the vendor's own.
- Aggregate platform metrics that would allow inference about other vendors.

---

## A3.8 Open questions

| # | Question | Assumption made here | Who owns it |
| --- | --- | --- | --- |
| Q1 | **Does Paystack permit a partial refund against a settled split, and whose money comes back?** | Unanswered. This is the P0-a gate (A3.4, Appendix A5 question (c)). | **P0-a split test — operator-run, LIVE keys** |
| Q2 | Model name and shape of the ledger entry | A `Settlement` model with `store` FK plus itemised entries; the exact table name is the ledger owner's. | Ledger/settlement owner |
| Q3 | Is the goodwill cap a fixed naira amount or a percentage of the order? | Capped and itemised; the cap's value is **not specified here** — it is a commercial decision. | Commercial policy owner |
| Q4 | Does the platform eat the Delivery Fee on a full refund, or does the vendor's ledger carry it? | Platform absorbs it. The vendor's ledger entry never includes Delivery Fee, because settlement is goods-value-only (E1 §5.2). | Settled by E1 §5.2; no schema dependency |
| Q5 | Chargeback window and dispute ratio before a shop is flagged | Not specified. Operationally the platform absorbs all of them in v1, so a ratio triggers *review*, not deduction. | Commercial policy owner |
| Q6 | Does the vendor's dispute suspend the ledger entry? | No. A disputed entry stays applied and is flagged. | Specified here (A3.5.1.7) |
| Q7 | Is there a hard cap on how negative a balance may go before support is paged? | Not specified. | Commercial policy owner |
| Q8 | Where do processor-initiated subaccount debits land if outcome 1 (A3.4) is the answer? | Requires a new ledger entry type and a change to E1 §5.3.5's wording. | **Blocked on Q1** |