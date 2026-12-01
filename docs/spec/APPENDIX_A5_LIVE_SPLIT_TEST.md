# SPEC APPENDIX A5 — P0-a: The Live Paystack Split Test

**Status:** **GATE — OPEN.** This is not a coding task and it is not optional.
**Version:** 1.0 · **Raised:** 2026-10-01
**Executable artefact:** `scripts/live/paystack_live_split_test.py`

---

## A5.0 Why this is a gate and not a task

Under the previous marketplace design, "what happens when you refund a
transaction that has already settled to a vendor's bank account" was one problem
among many, handled by a reserve and a delayed payout that everybody assumed
would absorb it.

Under **this** design it is the problem:

- **No reserve.** Nothing was withheld.
- **No delayed payout.** The money is already in the vendor's bank account.
- **No automated clawback.** The platform must recover explicitly.
- **No cross-vendor netting.** A dispute involves exactly one shop (A3.0).
- **The next settlement balance is permitted to go negative.** The vendor's
  money, and the vendor's goodwill, are on the line.

And the triggering event is not exotic. **A customer returning one item from a
three-week-old order is the normal case.** It will happen in week one.

Every part of the design that depends on the answer is currently an assumption:

| Assumed | Depends on | If wrong |
| --- | --- | --- |
| "There is no automated clawback" (E1 §5.3.5) | (c) | Paystack performs one. The vendor's bank statement moves money they never authorised, invisibly, and the Vendor Terms are wrong. |
| "The Platform bears Paystack's transaction charges" (E1 §5.5.1) | (b) | The vendor is silently charged Paystack's fees, and E1 §5.5.1 is wrong. |
| The split is built one way (A1.6, A3.5) | (a) | The settlement ledger's arithmetic is wrong. |

**Do not ship vendor settlement, vendor terms, or a vendor-facing balance
display until (c) is answered.** (a) and (b) can follow.

---

## A5.1 The three questions

### (a) How is the remainder to the main account expressed?

Two designs, and they are not equivalent:

- **(a1) Implicit remainder.** The split's `subaccounts` array lists only the
  vendors, shares are integers, and the main account takes whatever is left to
  100. Shares need not sum to 100.
- **(a2) Explicit entry.** The main account appears in the `subaccounts` array as
  an entry of its own, and shares must total exactly 100. The remainder is
  implicit.
- **(a3) Something else**, recorded verbatim.

**Why it matters.** It decides the shape of the settlement write. Under (a1) a
vendor at 0% cannot be expressed as an entry at all, and the platform's share is
whatever the arithmetic leaves. Under (a2) every checkout must round three
numbers to exactly 100, which is a rounding bug waiting for a large basket.

### (b) Who bears Paystack's transaction charges?

- **(b1) From the gross, before the split.** The vendor's share is net of
  Paystack's charges. **This contradicts E1 §5.5.1 and must be corrected there.**
- **(b2) From the platform's share.** The vendor receives its percentage of the
  gross and pays nothing. **This is what the design assumes.**
- **(b3) Charged to the main account only,** not appearing in any subaccount
  settlement.

**Why it matters.** Under (b1) the platform's "one global commission percentage"
is not actually what the vendor nets, and the E1 SCHEDULE 2 money table is
wrong. The decisive evidence is arithmetic, not prose: **does the vendor's bank
credit equal (gross x vendor share) exactly?**

### (c) Can the platform issue a PARTIAL refund against a SETTLED transaction, and what is the vendor's subaccount left with?

Two halves, and **both must be answered.**

**First half:** does Paystack accept the refund at all, or refuse it because the
split has settled?

**Second half:** whose money came back — the **vendor's** subaccount, or the
**platform's** main account?

| First half | Second half | What it means operationally |
| --- | --- | --- |
| **Refused** | n/a | The platform funds every post-settlement refund from its own balance and recovers it via an itemised ledger entry (A3.5). The vendor's bank statement never moves. The platform carries the cash-flow exposure. **This is the design in E1 §5.4 and it survives.** |
| **Accepted, platform debited** | main account | Same as above. **E1 §5.3.5's "no automated clawback" is true and can stand.** |
| **Accepted, vendor debited** | vendor subaccount | **Paystack performs an automated clawback.** E1 §5.3.5 is **false as written** and must be amended. The vendor's own bank statement moves money they never authorised, without the platform's ledger entry and without the vendor seeing it coming. Fixes required: pre-authorise subaccount debits at onboarding, add a `processor_debit` ledger entry type, surface it on the vendor dashboard (A3.7), and re-draft E1 §5.3.5. |

**This table is the whole deliverable of the test.** If the first half is
"refused", the design holds and this becomes routine. If the second half is
"vendor debited", the design needs a real change before a single vendor is
activated.

---

## A5.2 Running it

**The operator runs this personally, with live keys, once, when ready.** It is
not automated, not part of CI, and not something an agent should run.

```powershell
# PowerShell — live keys, supplied at run time, never committed
$env:PAYSTACK_SECRET_KEY        = "sk_live_..."
$env:SPLIT_TEST_BANK            = "058"          # a settlement bank you control
$env:SPLIT_TEST_ACCOUNT_NUMBER  = "0123456789"
$env:SPLIT_TEST_EMAIL           = "ops@example.com"
$env:SPLIT_TEST_AMOUNT          = "5000.00"      # optional, this is the default
$env:PLATFORM_COMMISSION_PERCENT= "20.00"        # optional, this is the default

python scripts/live/paystack_live_split_test.py
```

The two-subaccount variant, which is also worth running once, because it proves
the mechanics:

```powershell
$env:SPLIT_TEST_BANK_B           = "033"
$env:SPLIT_TEST_ACCOUNT_NUMBER_B = "0987654321"

python scripts/live/paystack_live_split_test.py --two-subaccounts
```

Under this model a single checkout produces **one** charge covering **one**
vendor, so the split is platform + one vendor, never platform + N vendors. The
second subaccount exists only to confirm the mechanics work the same way with
two, and is never how a real checkout behaves.

### A5.2.1 What the script refuses to do, in code

| Rule | Enforcement |
| --- | --- |
| No live keys, no run | Exits 2 with a refusal message |
| A **test** key (`sk_test_`), no run | Exits 2, and does not echo the key back |
| A malformed key, no run | Exits 2, and does not echo the key back |
| The secret key is never printed | The client's `repr` is redacted by construction (`PaystackClient(key=sk_live_[REDACTED, len=40])`); the script only ever prints that |
| The secret key is never written to disk | The script creates no files |
| No unattended runs possible | Several steps block on operator input |

`paystack/errors.py` additionally deep-redacts anything key-shaped out of
request bodies, response bodies, error payloads and `repr`s, so a credential
echoed back inside a nested Paystack object cannot reach a log aggregator.

### A5.2.2 Why the script blocks on a human

Three things it cannot do:

1. **Pay a real card.** Settling is the precondition for question (c). A
   transaction that never settles cannot answer it, and a sandbox transaction
   will never reproduce the live settlement behaviour.
2. **Read a subaccount balance.** **Paystack does not expose a per-subaccount
   balance through the public API.** The `/subaccount` endpoint returns
   configuration, not money. The script therefore asks the operator to read three
   readings from the Paystack dashboard — before any charge, after settlement,
   after the refund — and computes the delta itself.

   This is deliberate. The alternative is guessing, and a guess here is exactly
   what the gate exists to prevent.
3. **Decide which of the options is true** for (a) and (b), because both require
   looking at what actually landed in a bank account and comparing it against
   the arithmetic.

---

## A5.3 Cleanup — what Paystack permits, and what it does not

| Artefact | Can it be removed? | What the script does |
| --- | --- | --- |
| Split **group** | **Yes** | `DELETE /split/group/<id>` |
| **Subaccount** | **No.** Deactivate only | `PUT /subaccount/update` with `active: false` |
| **Split** | **No.** Deactivate only | Not created by this test |
| **Transaction** | **No.** Immutable history | Left in place |
| **Refund** | **No.** One-way | Left in place; a mistaken refund is corrected by a new refund in the opposite direction, never by an undo |

**A run leaves behind:** deactivated subaccounts, one deleted split group, one
live transaction, and one live refund. That is expected, and it is why the
script says so out loud during cleanup rather than implying a clean slate.

---

## A5.4 Recording the result

The answers exist only in the operator's terminal. The script deliberately
writes nothing to disk, so **they must be copied into the ticket by hand**.

The script prints a paste-ready spec amendment block naming the sections that
change. On any answer:

| Answer | Section that changes |
| --- | --- |
| (a) | `docs/spec/APPENDIX_A1_DEPENDENCY_DIAGRAM.md` A1.6 — settlement arithmetic |
| (b1) | `docs/legal/VENDOR_TERMS_OF_SERVICE.md` **§5.5.1** and **SCHEDULE 2** — "the Platform bears Paystack's transaction charges" becomes false |
| (c) refused, or platform debited | Nothing structural. **Close the gate.** Record the answer in A3.4 and move on |
| (c) vendor debited | `docs/legal/VENDOR_TERMS_OF_SERVICE.md` **§5.3.5** (no automated clawback — false), **§5.4** and **SCHEDULE 2**; `docs/spec/APPENDIX_A3_REFUND_CHARGEBACK_FLOW.md` **A3.4** and **A3.7** (new `processor_debit` ledger entry type); the vendor dashboard balance display |
| Any answer | `docs/spec/APPENDIX_A3_REFUND_CHARGEBACK_FLOW.md` **A3.8** Q1 — close the open question |

---

## A5.5 What is NOT blocked on this gate

Everything else can proceed in parallel:

- the store schema and the `store` foreign keys (A1);
- per-vendor categories, the vendor directory and its opt-in;
- the activation state machine and its wiring (`paystack/activation.py`, A2) —
  every transition up to and including `payout_setup_pending`;
- the scoping layer and the four-actor matrix (A4);
- the merchant-of-record posture and the chargeback position (E1 §3.3).

**What is blocked:** vendor settlement arithmetic, the vendor-facing balance
display, the final wording of the Vendor Terms on clawbacks and fees, and
activating the first real vendor.

---

## A5.6 Status

| Field | Value |
| --- | --- |
| Gate | **OPEN** |
| Answers recorded | none |
| Blocking | vendor settlement, vendor dashboard balance, E1 §5.3.5 / §5.5.1 wording, first vendor activation |
| Owner | the operator, personally, with live keys |
| Cost of running it | one live charge, one live refund, roughly 5 minutes plus the settlement window |
| Cost of not running it | discovering the answer from a customer's refund instead, at volume |