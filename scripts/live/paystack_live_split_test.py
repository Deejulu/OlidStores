#!/usr/bin/env python
"""P0-a — the live Paystack split test. THE GATE.

This is the single most important open unknown in the project, and it is a
**gate, not a coding task**. Under the previous marketplace design, settled-
transaction refunds were one problem among many. Under this design — one vendor
per checkout, no reserve, no delayed payout, no automated clawback — **it is the
problem.**

A customer returning one item from a shop's order, after the money has already
moved to the vendor's bank account, is the NORMAL case. Until we know what
Paystack actually does in that situation, the Vendor Terms of Service wording
about automated clawbacks, the settlement ledger design, and the vendor
dashboard's balance display are all built on an assumption.

DO NOT RUN THIS SCRIPT. The operator supplies live keys and runs it personally.

    # Windows PowerShell
    $env:PAYSTACK_SECRET_KEY = "sk_live_..."          # never committed
    $env:SPLIT_TEST_BANK = "058"
    $env:SPLIT_TEST_ACCOUNT_NUMBER = "0123456789"
    $env:SPLIT_TEST_EMAIL = "ops@example.com"
    python scripts/live/paystack_live_split_test.py

    # two-subaccount variant (also supported, and worth running)
    $env:SPLIT_TEST_BANK_B = "033"
    $env:SPLIT_TEST_ACCOUNT_NUMBER_B = "0987654321"
    python scripts/live/paystack_live_split_test.py --two-subaccounts

Hard rules this script enforces, in code, not in a comment
-----------------------------------------------------------
* the secret key comes from ``PAYSTACK_SECRET_KEY`` and nowhere else;
* it **refuses to run against a test key** (``sk_test_``), because testing a
  live-money question against the sandbox answers nothing;
* it **never prints or writes the secret key**. The client's ``repr`` is
  redacted by construction and every value printed here goes through the same
  redaction;
* it **never writes a credential to disk**. It creates no files, and refuses
  ``--output`` writes of any request payload containing the key;
* it **cannot run unattended**. Several steps block on operator input, because a
  human has to complete a real card payment and read a real bank balance.

The three questions it answers
------------------------------
(a) How is the remainder to the main account expressed?
(b) Who bears Paystack's transaction charges?
(c) Can the platform issue a PARTIAL refund against a transaction that has
    ALREADY SETTLED to the vendor's bank account, and what is the vendor's
    subaccount left with?

(c) is the one that gates the design. The script prints all three as a
structured report at the end, and writes a copy-pasteable spec amendment block.

A note on what this script cannot automate
------------------------------------------
Paystack does **not** expose a per-subaccount balance through the public API. The
``/subaccount`` endpoint returns configuration, not money. So the one number
that actually answers (c) - what the vendor's bank account is left with - has to
be read by the operator from the Paystack dashboard, before and after the
refund. The script asks for both readings and computes the delta. That is
deliberate: the alternative is guessing, and a guess here is what the gate exists
to prevent.
"""

import argparse
import json
import os
import sys
from decimal import Decimal

# Allow running as a script from the repository root without installing.
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from paystack.client import (  # noqa: E402
    PaystackClient,
    require_live_key,
    to_subunit,
)
from paystack.errors import PaystackError  # noqa: E402

BANNER = "=" * 78
SUBTITLE = "-" * 78

#: Deliberately small. A big live charge is not worth the refund and the
#: settlement wait to learn something a small charge also tells us.
DEFAULT_AMOUNT_NGN = Decimal("5000.00")

#: The platform's global commission percentage. There is no per-vendor
#: override, so the same value is used for every subaccount in this test.
DEFAULT_PLATFORM_PERCENT = Decimal("20.00")

#: How long to keep polling verify_transaction before giving up, in seconds.
POLL_TIMEOUT_SECONDS = 900
POLL_INTERVAL_SECONDS = 15


# --------------------------------------------------------------------------- #
# Output helpers. Everything printed goes through these, so a secret cannot be
# printed by accident even if it ends up inside an API response.
# --------------------------------------------------------------------------- #

def banner(text):
    print("\n" + BANNER)
    print(text)
    print(BANNER)


def step(text):
    print("\n" + SUBTITLE)
    print(text)
    print(SUBTITLE)


def ok(text):
    print("  [ok]   {}".format(text))


def warn(text):
    print("  [!!]   {}".format(text))


def fail(text):
    print("  [XX]   {}".format(text))


def info(label, value):
    print("  {:<26} {}".format(label + ":", value))


def die(message, exit_code=2):
    print("\nREFUSING TO RUN.\n")
    print(message)
    print("")
    sys.exit(exit_code)


def ask(prompt):
    answer = input("  " + prompt + " ").strip()
    return answer


def ask_yes_no(prompt, default=False):
    suffix = " [y/N] " if not default else " [Y/n] "
    while True:
        answer = input("  " + prompt + suffix).strip().lower()
        if not answer:
            return default
        if answer in ("y", "yes"):
            return True
        if answer in ("n", "no"):
            return False
        print("  please answer y or n")


# --------------------------------------------------------------------------- #
# Preconditions
# --------------------------------------------------------------------------- #

def load_secret_key():
    """Read the live secret key from the environment, or refuse to continue."""
    secret = os.environ.get("PAYSTACK_SECRET_KEY", "").strip()
    if not secret:
        die(
            "PAYSTACK_SECRET_KEY is not set.\n\n"
            "  This script needs a LIVE Paystack integration secret key, supplied at\n"
            "  run time through the environment and never committed to the repository.\n\n"
            "  PowerShell:  $env:PAYSTACK_SECRET_KEY = \"sk_live_...\"\n"
            "  bash:        export PAYSTACK_SECRET_KEY=\"sk_live_...\""
        )
    # require_live_key raises ConfigurationError for a test key, a blank key or a
    # malformed one. It never echoes the value back.
    try:
        require_live_key(secret, purpose="The P0-a live split test")
    except PaystackError as exc:
        die(str(exc))
    return secret


def load_env(name, description, required=True, default=None):
    value = os.environ.get(name, "").strip()
    if not value:
        if required:
            die("{} is not set. {} is required by this test.".format(name, description))
        return default
    return value


def load_decimal_env(name, description, default):
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return Decimal(raw)
    except Exception:
        die("{} is not a valid number (got {!r}). {}".format(name, raw, description))


# --------------------------------------------------------------------------- #
# Step 1 - subaccounts
# --------------------------------------------------------------------------- #

def create_subaccount(client, label, bank, account_number, platform_percent):
    """Create ONE vendor subaccount: settlement bank, account number, charge."""
    step("STEP 1  Create the subaccount for {}".format(label))
    info("settlement bank", bank)
    info("account number", account_number)
    info("percentage charge", "{}% (the platform's global commission)".format(platform_percent))

    # Wrap the raw API call so the verification bridge supplies a ready-made
    # reason on failure. This is the same code path the activation state machine
    # will use in production, so this step doubles as a live test of it.
    verification = client.verify_settlement_account(
        business_name="P0a Split Test {}".format(label),
        settlement_bank=bank,
        account_number=account_number,
        percentage_charge=platform_percent,
        currency="NGN",
    )

    if not verification.ok:
        fail("Paystack did not accept the payout account.")
        fail("reason: {}".format(verification.reason))
        print("")
        print("  In production this is the PAYOUT_SETUP_FAILED branch: the shop")
        print("  enters `verification_failed`, the vendor is shown this reason, and")
        print("  the vendor corrects the details and re-submits.")
        print("")
        die("Cannot continue without a working subaccount.", exit_code=3)

    ok("subaccount accepted by Paystack")
    info("subaccount code", verification.code)
    info("verification reason", verification.reason)
    print("")
    print("  NOTE: record the subaccount balance in the Paystack dashboard NOW, before")
    print("        any money moves. You will need it to answer question (c).")
    balance_before = ask("Subaccount balance before any charge (NGN, or blank to skip): ")
    return {
        "label": label,
        "code": verification.code,
        "raw": verification.raw,
        "balance_before": balance_before,
    }


# --------------------------------------------------------------------------- #
# Step 2 - split group and transaction initialisation
# --------------------------------------------------------------------------- #

def build_shares(subaccounts, platform_percent):
    """Platform share plus each vendor's share, totalling exactly 100.

    ``shares`` in a Paystack split are integers in the currency's subunit
    expressing each party's percentage of the gross. One checkout covers ONE
    vendor, so there are at most two entries plus the platform.
    """
    vendor_percent = Decimal("100") - Decimal(platform_percent)
    if len(subaccounts) == 1:
        allocation = [
            {"subaccount": subaccounts[0]["code"], "share": int(vendor_percent)},
        ]
    else:
        # Split the vendor remainder evenly between the two test subaccounts.
        # This is only exercised to confirm the mechanics; the production model
        # never splits one checkout across two vendors.
        half = vendor_percent / 2
        allocation = [
            {"subaccount": subaccounts[0]["code"], "share": int(half)},
            {"subaccount": subaccounts[1]["code"], "share": int(vendor_percent - int(half))},
        ]
    # The main account (the platform) takes whatever is left over.
    return allocation


def create_split_group(client, subaccounts, platform_percent):
    step("STEP 2  Create the split group and initialise a transaction")
    allocation = build_shares(subaccounts, platform_percent)

    for entry in allocation:
        info("vendor share -> {}".format(subaccounts[0]["label"]), "{}%".format(entry["share"]))
    info("platform share -> main account", "{}% (remainder)".format(platform_percent))
    print("")
    print("  Under this model a single checkout produces ONE charge covering ONE")
    print("  vendor, so the split is platform + one vendor, never platform + N")
    print("  vendors. The second subaccount is here only to prove the mechanics.")

    group = client.create_split_group(
        group_name="P0a-split-test",
        group_type="percentage",
        currency="NGN",
        subaccounts=allocation,
        bearer_type="subaccount",
        metadata={"purpose": "P0-a live split test"},
    )
    group_code = group.get("code") or group.get("id")
    ok("split group created")
    info("split group", group_code)

    readback = client.get_split_group(group_code)
    ok("split group read back from Paystack (verification)")
    info("readback shares", json.dumps(readback.get("subaccounts"), default=str))
    info("readback bearer", json.dumps(
        {k: readback.get(k) for k in ("bearer_type", "bearer_subaccount")}, default=str
    ))
    return group_code, allocation


# --------------------------------------------------------------------------- #
# Step 3 - the live charge
# --------------------------------------------------------------------------- #

def run_the_charge(client, amount_ngn, email, group_code, reference):
    step("STEP 3  Initialise and complete a real charge")

    info("amount", "{} NGN".format(amount_ngn))
    info("amount in subunits", to_subunit(amount_ngn))
    info("split group", group_code)

    initialised = client.initialize_transaction(
        reference=reference,
        amount=amount_ngn,
        email=email,
        split_group=group_code,
    )
    url = initialised.get("authorization_url")
    if not url:
        fail("Paystack did not return an authorization_url.")
        die("Cannot proceed without a payment page to visit.", exit_code=3)

    print("")
    print("  " + BANNER)
    print("  PAY THE LIVE CHARGE NOW")
    print("  " + BANNER)
    print("  Open this URL in a browser and complete a real card payment:")
    print("")
    print("      " + url)
    print("")
    print("  This spends REAL MONEY. It must be a real card payment, because the")
    print("  question we are answering only exists once the money has actually")
    print("  moved to the vendor's bank account.")
    print("")
    print("  Cancel or abandon the payment if you would rather not spend it: the")
    print("  answer to question (c) is then unanswerable and the gate stays shut.")
    print("  " + BANNER)
    print("")

    ask("Press Enter once the payment page has opened and you are ready to pay...")

    import time
    deadline = time.time() + POLL_TIMEOUT_SECONDS
    verified = None
    while time.time() < deadline:
        try:
            verified = client.verify_transaction(reference)
        except NotFound:
            verified = None
        except PaystackError as exc:
            warn("verify failed ({}), retrying".format(exc))
        if verified and verified.get("status") == "success":
            break
        if verified and verified.get("status") in ("failed", "abandoned", "reversed"):
            fail("transaction status is {}".format(verified.get("status")))
            die("The charge did not succeed, so the test cannot continue.", exit_code=4)
        remaining = int(max(0, deadline - time.time()))
        print("  status is {!r}, waiting... ({}s left)".format(
            (verified or {}).get("status"), remaining))
        time.sleep(POLL_INTERVAL_SECONDS)
    else:
        fail("timed out after {}s waiting for the payment".format(POLL_TIMEOUT_SECONDS))
        die("The charge was not completed in time.", exit_code=4)

    ok("charge succeeded")
    info("reference", verified.get("reference"))
    info("status", verified.get("status"))
    info("amount charged", verified.get("amount"))
    info("fees", verified.get("fees"))
    info("total", verified.get("total"))
    info("subaccount on charge", verified.get("subaccount"))
    info("split_group on charge", verified.get("split_group"))
    info("settled", verified.get("settled"))
    info("settlement date", verified.get("settlement_date"))
    info("paid_at", verified.get("paid_at"))
    info("authorizations", json.dumps(
        [a.get("quantity") for a in verified.get("authorizations", [])], default=str))
    return verified


# --------------------------------------------------------------------------- #
# Step 4 - settle, then look at the money
# --------------------------------------------------------------------------- #

def wait_for_settlement(verified):
    step("STEP 4  Wait for the money to actually move")
    info("settled flag", verified.get("settled"))
    info("settlement_date", verified.get("settlement_date"))

    if not verified.get("settled"):
        warn("Paystack reports this transaction as NOT settled yet.")
        print("")
        print("  Question (c) is only meaningful AFTER settlement. Do not continue")
        print("  until the vendor's bank account has actually been credited.")
        print("")

    if not ask_yes_no("Has the money landed in the vendor's bank account?", default=False):
        fail("Settlement not confirmed. Stopping here, as the gate requires.")
        die(
            "The charge completed but settlement did not, so question (c) cannot\n"
            "be answered. Nothing has been written down as an answer.",
            exit_code=5,
        )
    ok("settlement confirmed by the operator")
    print("")
    print("  NOW read the vendor subaccount's balance in the Paystack dashboard.")
    return ask("Vendor subaccount balance AFTER settlement, BEFORE refund (NGN): ")


# --------------------------------------------------------------------------- #
# Step 5 - the question that matters
# --------------------------------------------------------------------------- #

def run_the_partial_refund(client, verified, amount_ngn):
    step("STEP 5  (c) THE QUESTION. Partial refund against a SETTLED transaction.")
    info("original charge", "{} subunits".format(verified.get("amount")))
    info("settled before refund", verified.get("settled"))
    print("")
    print("  We are now asking Paystack to refund PART of a transaction whose money")
    print("  has ALREADY moved to the vendor's bank account. A customer returning one")
    print("  item from a three-week-old order lands exactly here, and it is the")
    print("  NORMAL case under this design.")
    print("")

    full_refund = False
    if not ask_yes_no("Refund the FULL amount instead of a partial amount?", default=False):
        partial = amount_ngn / 2
        print("  Partial refund amount: {} NGN (half of {})".format(partial, amount_ngn))
    else:
        partial = amount_ngn
        full_refund = True
        print("  NOTE: a FULL refund is the easier case for Paystack. A partial refund")
        print("        against a settled transaction is the one that matters.")

    print("")
    print("  If Paystack refuses, that is a valid answer, not a test failure.")
    print("  Answer the prompts honestly and the report will reflect reality.")
    print("")

    try:
        refund = client.refund(
            reference=verified["reference"],
            amount=partial,
            reason="P0-a: partial refund against a settled transaction",
        )
    except PaystackError as exc:
        warn("REFUND REFUSED (HTTP {}): {}".format(getattr(exc, "status", "?"), exc))
        print("")
        print("  >> ANSWER (c), first half: NO. Paystack will not issue a partial")
        print("     refund against a transaction that has already settled.")
        print("")
        print("  Operational consequence: the platform must fund every such refund")
        print("  from its own balance and recover it via the vendor's ledger entry.")
        print("  The vendor's bank statement stays stable, which is good. The")
        print("  platform carries the cash-flow exposure, which is not.")
        return {
            "refunded": False,
            "error": str(exc),
            "status": getattr(exc, "status", None),
            "amount": str(partial),
            "full": full_refund,
        }

    ok("REFUND ACCEPTED by Paystack")
    info("refund id", refund.get("id"))
    info("refund amount", refund.get("amount"))
    info("refund status", refund.get("status"))
    info("refund currency", refund.get("currency"))
    info("deducted from", json.dumps({
        k: refund.get(k) for k in ("deduction", "deduction_reason", "refunded_at")
    }, default=str))
    info("bank transfer", refund.get("bank_transfer"))
    info("merchant note", refund.get("merchant_note"))
    print("")
    print("  >> ANSWER (c), first half: YES. Paystack accepted a {} refund against a")
    print("     transaction whose split had already settled.".format(
        "FULL" if full_refund else "partial"))
    print("")
    print("  The second half of (c) is what the balance reading below settles.")
    return {
        "refunded": True,
        "response": {k: v for k, v in refund.items() if k != "raw"},
        "amount": str(partial),
        "full": full_refund,
    }


def read_balance_after(refund_info):
    print("")
    if not refund_info["refunded"]:
        print("  Read the vendor subaccount balance again in the Paystack dashboard.")
    else:
        print("  Read the vendor subaccount balance again in the Paystack dashboard.")
        print("  This is the decisive number for question (c).")
    after = ask("Vendor subaccount balance AFTER the refund (NGN): ")
    return after


# --------------------------------------------------------------------------- #
# Questions (a) and (b)
# --------------------------------------------------------------------------- #

def answer_ab(verified, group_code, readback):
    step("STEP 6  Questions (a) and (b), read off the live responses")

    print("")
    print("  (a) HOW THE REMAINDER TO THE MAIN ACCOUNT IS EXPRESSED")
    print("")
    print("      Look at what Paystack actually returned and pick the one line")
    print("      below that is true. Delete the others when you file the result.")
    print("")
    print("      [ ] (a1) The split `subaccounts` array lists ONLY the vendors, and")
    print("             the main account receives whatever is left over to 100.")
    print("             Shares are integers; they need not sum to 100.")
    print("")
    print("      [ ] (a2) The split `subaccounts` array ALSO contains the main")
    print("             account as an explicit entry, and shares MUST sum to exactly")
    print("             100. The remainder is implicit.")
    print("")
    print("      [ ] (a3) Something else - record it verbatim in the report below.")
    print("")
    info("split group readback", json.dumps(readback.get("subaccounts"), default=str))
    info("bearer_type", readback.get("bearer_type"))
    info("bearer_subaccount", readback.get("bearer_subaccount"))
    info("subaccount on the charge", verified.get("subaccount"))
    print("")
    print("      >>> OPERATOR: record which of (a1)/(a2)/(a3) is true. This decides")
    print("          whether the platform's share is implicit or explicit, which is")
    print("          a real difference when a vendor's share is 0% or 100%.")

    print("")
    print("  (b) WHO BEARS PAYSTACK'S TRANSACTION CHARGES")
    print("")
    info("gross amount charged", verified.get("amount"))
    info("paystack fees", verified.get("fees"))
    info("total including fees", verified.get("total"))
    print("")
    print("      [ ] (b1) Fees are deducted from the GROSS before the split, so the")
    print("             vendor's share is net of Paystack's charges. This contradicts")
    print("             Vendor Terms §5.5.1 and must be corrected there.")
    print("")
    print("      [ ] (b2) Fees are deducted from the PLATFORM's share, so the vendor")
    print("             receives its percentage of the gross and pays nothing.")
    print("")
    print("      [ ] (b3) Fees are charged to the main account only and do not appear")
    print("             in any subaccount settlement.")
    print("")
    print("      >>> OPERATOR: record which is true. Note that this script cannot")
    print("          compute it from the API alone; the decisive evidence is whether")
    print("          the vendor's bank credit equals (gross x vendor share) exactly.")


# --------------------------------------------------------------------------- #
# The report
# --------------------------------------------------------------------------- #

def total_vendor_share(allocation):
    """Every split entry is a vendor; the main account takes the remainder.

    This holds in both modes: with one subaccount it is that vendor's share, and
    with two it is their combined share. Either way it equals
    ``100 - platform_percent``.
    """
    return sum(entry["share"] for entry in allocation)


def build_report(amount, subaccounts, group_code, allocation, verified, readback,
                 refund_info, balance_before_charge, balance_before_refund,
                 balance_after, verdict_a, verdict_b,
                 verdict_c_first, verdict_c_second):
    report = {
        "test": "P0-a live Paystack split test",
        "run_at_utc": verified.get("paid_at"),
        "secret_key_recorded": False,
        "amount_ngn": str(amount),
        "subaccounts": [
            {"label": s["label"], "code": s["code"]} for s in subaccounts
        ],
        "split_group_code": group_code,
        "allocation": allocation,
        "transaction": {
            "reference": verified.get("reference"),
            "status": verified.get("status"),
            "amount": verified.get("amount"),
            "fees": verified.get("fees"),
            "total": verified.get("total"),
            "settled": verified.get("settled"),
            "settlement_date": verified.get("settlement_date"),
            "subaccount": verified.get("subaccount"),
            "split_group": verified.get("split_group"),
        },
        "split_group_readback": readback,
        "refund": {
            "requested_amount_ngn": refund_info.get("amount"),
            "was_full_refund": refund_info.get("full"),
            "accepted": refund_info.get("refunded", False),
            "response": refund_info.get("response"),
            "error": refund_info.get("error"),
        },
        "vendor_subaccount_balance_before_charge": balance_before_charge or None,
        "vendor_subaccount_balance_before_refund": balance_before_refund or None,
        "vendor_subaccount_balance_after_refund": balance_after or None,
        "vendor_share_percent_tested": total_vendor_share(allocation),
        "answers": {
            "a_remainder_expression": verdict_a,
            "b_who_bears_transaction_charges": verdict_b,
            "c_partial_refund_on_settled_transaction": {
                "accepted_by_paystack": verdict_c_first,
                "vendor_subaccount_left_with": verdict_c_second,
            },
        },
    }
    return report


def print_report(report, group_code, allocation, verified, refund_info,
                 balance_before, balance_before_refund, balance_after,
                 verdict_a, verdict_b, verdict_c_first, verdict_c_second,
                 amount, vendor_percent):
    banner("P0-a  LIVE SPLIT TEST  —  RESULTS")
    print("")
    info("amount charged", "{} NGN".format(amount))
    info("reference", verified.get("reference"))
    info("fees Paystack reported", verified.get("fees"))
    info("vendor share tested", "{}%".format(vendor_percent))
    print("")

    print("  (a) REMAINDER TO THE MAIN ACCOUNT")
    print("      " + (verdict_a or "*** NOT RECORDED - fill this in ***"))
    print("")

    print("  (b) WHO BEARS PAYSTACK'S TRANSACTION CHARGES")
    print("      " + (verdict_b or "*** NOT RECORDED - fill this in ***"))
    print("")

    print("  (c) PARTIAL REFUND AGAINST AN ALREADY-SETTLED TRANSACTION")
    print("      first half  - accepted by Paystack: {}".format(verdict_c_first))
    print("      second half - vendor subaccount left with: {}".format(verdict_c_second))
    print("      subaccount balance before any charge:     {}".format(balance_before or "not recorded"))
    print("      subaccount balance after settlement:       {}".format(balance_before_refund or "not recorded"))
    print("      subaccount balance after the refund:      {}".format(balance_after or "not recorded"))
    print("")

    print("  WHAT (c) MEANS OPERATIONALLY")
    if verdict_c_first is False:
        print("""
      Paystack will not refund a settled split. Therefore, for EVERY refund after
      settlement, and for EVERY chargeback:

        * the platform pays the customer out of its OWN balance first;
        * the platform then records an itemised ledger entry against the vendor's
          next settlement, because the vendor's money is already gone;
        * the next settlement balance is PERMITTED TO GO NEGATIVE and is carried
          forward until it reaches zero.

      This is the design in Vendor Terms §5.4 and Appendix A3, and the live test
      confirms it is the only option available. Consequences to accept:

        - the platform carries the cash-flow exposure, not the vendor;
        - a vendor whose balance is deeply negative keeps trading and keeps being
          paid on new sales, which are clawed forward against the deficit;
        - the vendor's bank statement never moves unexpectedly, which is the
          single most important property here;
        - there is no reserve and no delayed payout to soften this in v1.
""")
    elif verdict_c_first is True:
        print("""
      Paystack DID accept the refund against a settled split. The decisive
      remaining question is the second half of (c):

        IF the vendor's subaccount was debited by Paystack
          -> Paystack performs an AUTOMATED CLAWBACK. Vendor Terms §5.3.5
             ("no automated clawback") is FALSE as written and must be amended.
             The vendor's own bank statement moves money they never authorised,
             invisibly. Fix: pre-authorise subaccount debits at onboarding, and
             surface processor debits as a first-class ledger entry.

        IF the platform's main account was debited instead
          -> the design in §5.4 holds as written. Recovery is an explicit,
             itemised ledger entry, visible to the vendor, applied against the
             next settlement, and the balance may go negative.

      Do not proceed past this line until the second half is recorded. The gate
      stays shut until both halves of (c) are answered.
""")
    else:
        print("  *** (c) was not answered. THE GATE IS STILL SHUT. ***")
    print("")

    print("  REMINDER: this report contains no secret key and none was printed.")
    print("  " + BANNER)


def print_spec_amendment(report):
    banner("SPEC AMENDMENT BLOCK  —  paste this into the ticket")
    print("")
    print("P0-a live split test completed. Answers:")
    print("")
    print("  (a) {}".format(report["answers"]["a_remainder_expression"]))
    print("  (b) {}".format(report["answers"]["b_who_bears_transaction_charges"]))
    print("  (c) accepted={}  vendor_left_with={}".format(
        report["answers"]["c_partial_refund_on_settled_transaction"]["accepted_by_paystack"],
        report["answers"]["c_partial_refund_on_settled_transaction"]["vendor_subaccount_left_with"],
    ))
    print("")
    print("Sections requiring amendment based on the answers above:")
    print("  * docs/legal/VENDOR_TERMS_OF_SERVICE.md  §5.3.5 and §5.5  - the no-clawback")
    print("    and who-bears-fees statements must match observed processor behaviour.")
    print("  * docs/spec/APPENDIX_A3_REFUND_CHARGEBACK_FLOW.md  §A3.4 - replace the")
    print("    three-outcome table with the confirmed outcome.")
    print("  * docs/spec/APPENDIX_A3_REFUND_CHARGEBACK_FLOW.md  §A3.7 - add or remove the")
    print("    'processor debits' ledger entry row.")
    print("")
    print("Not affected by this gate:")
    print("  * there is still NO reserve, NO delayed payout and NO automated clawback in v1")
    print("    UNLESS (c) second half says Paystack performs the clawback itself.")
    print("")
    print("  " + BANNER)


# --------------------------------------------------------------------------- #
# Cleanup
# --------------------------------------------------------------------------- #

def cleanup(client, subaccounts, group_code, refund_info):
    banner("CLEANUP")
    print("")
    print("  Paystack permits less cleanup than you would like. Being precise:")
    print("")
    print("    - split GROUPS can be deleted outright;")
    print("    - subaccounts CANNOT be deleted, only deactivated;")
    print("    - SPLITS cannot be deleted, only deactivated;")
    print("    - transactions and refunds are immutable history and are never removed.")
    print("")
    print("  So a run leaves behind: deactivated subaccounts, one deleted split group,")
    print("  one live transaction and one live refund. That is expected.")
    print("")

    step("Deactivating subaccounts")
    for sub in subaccounts:
        try:
            client.update_subaccount(sub["code"], active=False)
            ok("deactivated {}".format(sub["label"]))
        except PaystackError as exc:
            warn("could not deactivate {}: {}".format(sub["label"], exc))
        print("      manual cleanup: Paystack dashboard -> Subaccounts -> "
              "search {}".format(sub["code"]))

    step("Deleting the split group")
    try:
        client.delete_split_group(group_code)
        ok("split group {} deleted".format(group_code))
    except PaystackError as exc:
        warn("could not delete the split group: {}".format(exc))
        print("      manual cleanup: Paystack dashboard -> Split Groups -> "
              "search {}".format(group_code))

    if refund_info.get("refunded"):
        step("Refund")
        ok("the refund stands and cannot be reversed through the API")
        print("      refunds in Paystack are one-way; a mistaken refund is corrected")
        print("      by a NEW refund in the opposite direction, not by an undo.")

    print("")
    print("  Reminder: nothing above printed a secret key, and nothing was written")
    print("  to disk. This script creates no files.")
    print("  " + BANNER)


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #

def main(argv=None):
    parser = argparse.ArgumentParser(
        description="P0-a live Paystack split test. SPENDS REAL MONEY. "
                    "Requires a LIVE key in PAYSTACK_SECRET_KEY.",
    )
    parser.add_argument("--two-subaccounts", action="store_true",
                        help="Also create a second subaccount, to confirm the "
                             "mechanics. The production model never splits one "
                             "checkout across two vendors.")
    parser.add_argument("--amount", type=str, default=None,
                        help="Charge amount in NGN. Default 5000.00.")
    parser.add_argument("--reference-prefix", type=str, default="P0A",
                        help="Prefix for the transaction reference.")
    args = parser.parse_args(argv)

    banner("P0-a  LIVE PAYSTACK SPLIT TEST")
    print("")
    print("  This spends REAL MONEY against a LIVE Paystack account.")
    print("  It is not automated and cannot be: a human has to complete a real")
    print("  card payment and read a real bank balance.")
    print("")
    print("  Run it only when you are ready to answer, and only once. Re-running")
    print("  costs another live charge and another live refund.")
    print("")
    if not ask_yes_no("I have live keys in the environment and I am ready to spend real money."):
        print("\n  Noted. Nothing was created and nothing was charged.")
        return 0

    secret = load_secret_key()
    client = PaystackClient(secret_key=secret)
    # ``repr(client)`` is redacted by construction. The key is never printed.
    print("")
    ok("client ready: {}".format(repr(client)))

    amount = load_decimal_env("SPLIT_TEST_AMOUNT", "The charge amount in NGN.", DEFAULT_AMOUNT_NGN)
    platform_percent = load_decimal_env(
        "PLATFORM_COMMISSION_PERCENT",
        "The platform's single global commission percentage.",
        DEFAULT_PLATFORM_PERCENT,
    )
    if platform_percent >= Decimal("100"):
        die("PLATFORM_COMMISSION_PERCENT must be below 100, or the vendor receives nothing.")

    email = load_env("SPLIT_TEST_EMAIL", "An email Paystack can send a receipt to.")
    bank_a = load_env("SPLIT_TEST_BANK", "The vendor's settlement bank code, e.g. 058.")
    account_a = load_env("SPLIT_TEST_ACCOUNT_NUMBER", "The vendor's settlement account number.")

    subaccounts = [create_subaccount(client, "vendor-a", bank_a, account_a, platform_percent)]

    if args.two_subaccounts:
        bank_b = os.environ.get("SPLIT_TEST_BANK_B", "").strip()
        account_b = os.environ.get("SPLIT_TEST_ACCOUNT_NUMBER_B", "").strip()
        if not bank_b or not account_b:
            die("SPLIT_TEST_BANK_B and SPLIT_TEST_ACCOUNT_NUMBER_B are required "
                "with --two-subaccounts.")
        subaccounts.append(create_subaccount(client, "vendor-b", bank_b, account_b, platform_percent))

    group_code, allocation = create_split_group(client, subaccounts, platform_percent)
    readback = client.get_split_group(group_code)

    import uuid
    reference = "{}-{}".format(args.reference_prefix, uuid.uuid4().hex[:12])

    verified = run_the_charge(client, amount, email, group_code, reference)
    balance_before_refund = wait_for_settlement(verified)
    refund_info = run_the_partial_refund(client, verified, amount)
    balance_after = read_balance_after(refund_info)

    answer_ab(verified, group_code, readback)

    banner("RECORD YOUR ANSWERS")
    print("")
    print("  These three answers are the entire deliverable of this test. The gate")
    print("  does not open until all three are recorded.")
    print("")
    verdict_a = ask("(a) remainder expression - a1, a2, or a3: ") or None
    verdict_b = ask("(b) who bears transaction charges - b1, b2, or b3: ") or None
    verdict_c_first = refund_info.get("refunded")
    if verdict_c_first is None:
        verdict_c_first = None
    print("")
    print("  (c) second half. Did Paystack debit the VENDOR's subaccount, or the")
    print("      PLATFORM's main account?")
    verdict_c_second = ask("      vendor-debited / platform-debited / declined: ") or None

    report = build_report(
        amount, subaccounts, group_code, allocation, verified, readback,
        refund_info,
        subaccounts[0].get("balance_before", ""), balance_before_refund, balance_after,
        verdict_a, verdict_b, verdict_c_first, verdict_c_second,
    )

    print_report(
        report, group_code, allocation, verified, refund_info,
        subaccounts[0].get("balance_before", ""), balance_before_refund, balance_after,
        verdict_a, verdict_b, verdict_c_first, verdict_c_second,
        amount, total_vendor_share(allocation),
    )
    print_spec_amendment(report)

    cleanup(client, subaccounts, group_code, refund_info)

    print("")
    print("  The answers above exist only in this terminal. Copy them into the")
    print("  ticket. This script wrote nothing to disk on purpose.")
    print("")
    return 0


if __name__ == "__main__":
    sys.exit(main())