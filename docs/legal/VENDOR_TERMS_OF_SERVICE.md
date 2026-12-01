# Vendor Terms of Service

| Field | Value |
| --- | --- |
| Document | Vendor Terms of Service |
| **Version** | **1.0** |
| **Effective date** | **2026-10-01** |
| Supersedes | None. This is version 1.0 and the first version issued. |
| Applies to | Every Vendor who operates a Shop on the Olid Stores platform |
| Status | Issued for signature. Becomes binding on a Vendor from the moment that Vendor's application is approved and the Vendor accepts these terms in the activation flow. |
| Governing law | Federal Republic of Nigeria |
| Counterparty | Olid Stores Ltd ("the Platform", "we", "us") |

---

## 0. How to read this document

This document is a contract. It is versioned. When we change it we issue a new
version number and a new effective date, and we will ask every Vendor to accept
the new version before it applies to them.

A Vendor's continued operation of a Shop after an effective date, or the Vendor's
acceptance of the version in the activation flow, is acceptance of this version.
If you do not accept a version, your Shop will not be activated and, if it is
already active, we will suspend it rather than continue on terms you have not
accepted.

Terms that are **REQUIRED** are conditions of the Platform's agreement with you.
Terms marked **OPTIONAL** only apply if you have actively chosen them and they
are recorded as chosen on your Shop record.

---

## 1. Definitions

1.1 **Platform.** The website, the mobile and web applications, the checkout, the
payment processing, the customer accounts, the vendor dashboards and the related
software operated by Olid Stores Ltd at olidstores.com.

1.2 **Vendor.** The person or registered business that submits an application to
operate a Shop.

1.3 **Shop.** The Vendor's own storefront on the Platform, at its own URL of the
form `https://olidstores.com/shops/<your-shop-slug>/`. A Shop is the Vendor's
storefront. It is not a department inside someone else's store, and it does not
appear inside any other Vendor's Shop.

1.4 **Products.** The goods the Vendor lists in their Shop.

1.5 **Categories.** The taxonomy the Vendor maintains for their own Products.
Categories are per-Vendor. The Vendor's categories are theirs alone and are not
shared with, merged into, or displayed alongside any other Vendor's categories.

1.6 **Customer.** A person who holds an account on the Platform. One Customer
account works across the whole Platform. Identity is shared between Shops; the
commercial relationship is not.

1.7 **Order.** A single purchase by a single Customer from a single Shop. Because
a Customer may only ever buy from one Vendor per checkout, one payment charge
produces exactly one Order and exactly one Vendor's settlement.

1.8 **Gross Order Value.** The total amount charged to the Customer for an Order,
comprising the value of the Products ordered and the Platform's Delivery Fee.

1.9 **Delivery Fee.** The fee the Platform charges the Customer for delivery. The
Platform delivers the Order to the Customer.

1.10 **Goods Value.** Gross Order Value less the Delivery Fee.

1.11 **Commission.** The single, global percentage of Goods Value retained by the
Platform. Commission is set by the Platform. There is no per-Vendor override of
the Commission rate in this version.

1.12 **Settlement.** The amount payable to the Vendor for an Order, being Goods
Value less Commission, less any other amount properly deductible under this
document.

1.13 **Platform Fees.** Paystack's transaction charges and any other charge levied
by a payment processor on a transaction. Paystack's charges are deducted by
Paystack, not by us, and the mechanics of that deduction are what the live split
test (Appendix A5 / the P0-a split test) was commissioned to establish.

1.14 **Settlement Account.** The bank account registered with the payment
processor in the Vendor's name, which the processor credits automatically.

1.15 **Business Day.** Any day other than a Saturday, Sunday or Nigerian public
holiday.

---

## 2. Your Shop is your own storefront

2.1 You operate your own Shop, on your own URL. Your Shop's identity, its slug
and its address belong to you for the life of the Shop.

2.2 **Shop slugs are permanent.** The slug you are assigned is permanent. It is
never recycled, never reassigned to another Vendor and never reissued to you for
a different business. If you leave the Platform, the slug is retired and is not
given to anyone else.

2.3 You control your own Products, your own Categories, your own descriptions,
your own imagery, your own pricing and your own branding. The Platform does not
edit your catalogue on your behalf and you may not use the Platform's
administrative access to another Vendor's Shop.

2.4 You grant the Platform a non-exclusive, worldwide, royalty-free licence to
host, display, transmit, promote and take payment for your Products and your
branding for as long as your Shop is listed on the Platform. The licence ends when
your Shop is delisted. The licence does not transfer any ownership of your
Products, your brand name or your trade marks to the Platform.

2.5 You may not use the Platform to sell anything unlawful, anything infringing
the intellectual property rights of a third party, anything misdescribed, or any
product you are not legally entitled to sell in Nigeria.

2.6 **Listing in the vendor directory is OPTIONAL and is OFF by default.** The
directory at `/shops/` lists Shops, never Products. If you opt in, your Shop's
brand name and Shop URL appear there. If you do not opt in, your Shop is
reachable only by its own URL and does not appear in the directory. You may opt
out at any time.

2.7 **Your contact details are OPTIONAL.** Your brand name is visible by default.
Your phone number, email address and social handles are disclosed to Customers
only if you have actively opted in to disclose them, and the signup form tells
you exactly what will be disclosed if you do. You may withdraw that consent at
any time.

---

## 3. The Platform is the merchant of record

3.1 For every Order placed in your Shop, **the Platform is the merchant of record**.
The Customer's contract to buy goods is with the Platform, on the Platform's
Shop. The Platform issues the receipt, the Platform issues the refund, the
Platform issues the tax and regulatory documentation, and the Platform's name is
what appears on the Customer's statement.

3.2 You are not the merchant of record. You are the supplier whose goods the
Platform sells on your behalf under this agreement.

3.3 **The Platform bears the chargeback.** Where a Customer, a card issuer or a
bank disputes a charge, the Platform is the party the issuer pursues and the
Platform absorbs that loss in the first instance. You are not the merchant of
record and are not named as the merchant on the Customer's statement.

3.4 Because the Platform takes the chargeback first and you are the supplier, you
authorise the Platform to recover that loss from your settlement. This is
section 5, and it is the single most important commercial term in this document.

---

## 4. How a Vendor is authorised

4.1 Vendor authorisation on the Platform derives **solely** from a
StoreMembership record linking you to your Shop. There is no other route to
Vendor status. A user account, a staff flag, an admin grant or a role value on
your account does not by itself make you a Vendor of any Shop.

4.2 In version 1.0 the only Vendor role issued is `owner`. The permission matrix
is structured for further roles and no further role is issued in version 1.0.
You will not be granted manager or staff in this version, and no feature that
depends on those roles is available to you in this version.

4.3 Only members holding an active StoreMembership on a Shop may see that Shop's
Products, Orders, Customers and reports. An account that is a Customer on the
Platform is not a Vendor anywhere.

4.4 You may not share your account credentials, your dashboard links, or any
Customer data with any person who is not a member of your Shop's
StoreMembership.

4.5 If your Shop membership is removed, your access is revoked immediately, and
your obligation to be accurate about your Products and to hand off fulfilment
survives the removal.

---

## 5. Money: settlement, deductions, refunds and chargebacks

### 5.1 The global Commission

5.1.1 There is **ONE global commission percentage**, set by the Platform. It
applies identically to every Vendor on the Platform. It is not negotiable
per-Vendor in this version and there is no per-Vendor override.

5.1.2 Commission is charged on **Goods Value only**.

### 5.2 Delivery Fees belong to the Platform

5.2.1 The Platform delivers Orders to Customers. Delivery is the Platform's
obligation and the Platform's cost.

5.2.2 **The Platform retains one hundred percent of the Delivery Fee on every
Order.** The Delivery Fee is never included in your Settlement. Your Settlement
is computed on Goods Value only.

5.2.3 Because the Delivery Fee is excluded from your Settlement before Commission
is applied, Commission is never charged on the Delivery Fee.

### 5.3 Settlement is automatic and is goods value only

5.3.1 When a Customer pays for an Order, the payment processor splits the charge
between your Settlement Account and the Platform's main account under the split
configuration registered for your Shop.

5.3.2 **Your share settles to your registered bank account automatically.** You do
not invoice the Platform, you do not submit a settlement request, and there is no
settlement schedule you have to meet.

5.3.3 **There is NO reserve in version 1.0.** The Platform does not hold a
percentage of your Settlement back, does not hold it in a pending or rolling
balance, and does not apply a rolling reserve of any kind.

5.3.4 **There is NO delayed payout in version 1.0.** There is no payout schedule,
no payout cycle, no clearing window, no "next payout run", and no hold period of
any kind. Funds settle automatically as the payment processor's normal
settlement cycle runs.

5.3.5 **There is NO automated clawback in version 1.0.** Nothing is
automatically recovered from a future payment. Every deduction described in this
section is either a deduction the processor performs as part of the split
itself, or a deduction the Platform is expressly authorised to make under
section 5.4 and applies as an explicit, itemised ledger entry that appears on
your dashboard.

5.3.6 Stated plainly, because it is unusual: **in version 1.0 there is nothing
between the Customer's payment and your bank account other than the payment
processor's own processing time.** If you need cash-flow smoothing after launch,
arrange it with your own bank.

### 5.4 You authorise deduction of refunds and chargebacks

5.4.1 **You authorise the Platform to deduct refunds and chargebacks against your
Settlement.** Where the Platform refunds a Customer, or where a chargeback is
raised against an Order in your Shop, the Platform may deduct that amount from
amounts that would otherwise be settled to you.

5.4.2 **A chargeback reduces your next settlement balance.**

5.4.3 **That next settlement balance is permitted to go negative.** If the
chargeback, refund and deduction amounts exceed the amount otherwise payable to
you in the next settlement, the balance is permitted to be **negative**. The
Platform will not cap the balance at zero, will not absorb the excess on your
behalf, and will not wait for the balance to recover before applying a further
deduction.

5.4.4 A negative balance is carried forward and is deducted from subsequent
settlements until it reaches zero, after which normal settlement resumes. It is
never forgiven, automatically or otherwise, and there is no write-off in version
1.0.

5.4.5 If your balance is negative, you continue to trade. You continue to receive
Orders. The Platform does not suspend a Shop for a negative balance as an
automatic matter. Suspension for non-payment is a matter for section 8, and
requires the notice period in section 8.2.

5.4.6 Every deduction is itemised on your dashboard with the Order it relates to,
the amount, the reason and the date. You may dispute an itemised deduction in
writing within 30 days. A disputed deduction is not removed while the dispute is
open, but it is flagged as disputed on your dashboard.

5.4.7 Deductions under this section are capped at the Goods Value of the Orders
placed in your Shop, plus Platform Fees attributable to those Orders, less amounts
already settled to you. The Platform will not pursue you for a negative balance as
a debt; it will carry the balance forward and recover it from future settlement.

### 5.5 Who bears the payment processor's charges

5.5.1 Paystack's transaction charges are borne by the Platform, out of the
Delivery Fee and out of the Platform's own share. They are not deducted from your
Settlement.

5.5.2 This is a statement of intent. The exact mechanics of how the processor
expresses the Platform's share were established by a live test against Paystack
before this version was issued; if the live test shows the processor's charges
are deducted from the gross amount before the split rather than from the
Platform's share, the Platform absorbs the difference and this section does not
change.

---

## 6. Your responsibilities as Vendor

### 6.1 Product accuracy — you own this

6.1.1 **You are solely responsible for the accuracy of your Products.** Titles,
descriptions, specifications, dimensions, materials, weight, condition, care
instructions, images, stock counts and prices are yours. The Platform does not
verify, audit or warrant them.

6.1.2 You must not list a Product at a price you know to be wrong, and must not
list a Product you cannot deliver. Pricing errors that you caused are deducted
under section 5.4 in the same way as any other refund.

6.1.3 Stock counts on your Shop are yours to maintain. The Platform's stock
display is a reflection of your data, not an independent measurement.

6.1.4 You must keep your Shop's information accurate as your business changes,
including your Categories and your opt-in disclosure settings.

### 6.2 Fulfilment handoff — you own this

6.2.1 **The Platform delivers. You pack and hand off.** The Customer-facing
promise the Platform makes on delivery is the Platform's to keep, but the goods
must physically leave your control in a condition that lets the Platform deliver
them.

6.2.2 You must dispatch every Order within the dispatch window you published on
the Order. Dispatch means: the goods are packed, correctly labelled, in the
carrier's custody or handed to the Platform's delivery partner, with any
tracking or handoff reference recorded on the Order.

6.2.3 A dispatch you have not recorded is a dispatch you cannot evidence. If a
Customer disputes an Order and there is no dispatch record, the dispute is
decided against you.

6.2.4 You must pack to survive delivery. Wrong items, missing items, damaged
packaging, missing components and incorrect variants are your responsibility and
are deducted under section 5.4.

### 6.3 Law and conduct

6.3.1 You must be duly registered to trade, and must hold any licences your
products require.

6.3.2 You must comply with Nigerian consumer protection law, and with any
product-specific regulation that applies to what you sell.

6.3.3 You must not attempt to influence a Customer's review of your Shop or any
other Shop through incentives, and must not attempt to extract a Customer's
contact details for off-platform trading.

---

## 7. Activation

7.1 A Shop passes through these states, in order:
`draft` → `submitted` → `approved` → `payout_setup_pending` → `active`.

7.2 A Shop may also enter `verification_failed` or `suspended`.

7.3 **The Platform (the person who administers the Platform) approves the
business.** The Platform approves the business on the strength of your
registration and your Products.

7.4 **Paystack subaccount creation is the bank verification.** When the Platform
attempts to register your Settlement Account with the payment processor, the
processor's acceptance or rejection of that account is the verification step.
There is no separate document-upload verification round in version 1.0.

7.5 If the processor rejects your Settlement Account, the Shop enters
`verification_failed` and you are told why and what to correct. You may correct
the details and re-submit. Re-submission returns the Shop to the approval step.

7.6 A Shop becomes visible to Customers only when it is `active` and its owner has
opted in to directory listing.

7.7 The full state machine, including what is allowed and blocked in each state,
is specified in the platform specification, Appendix A2.

---

## 8. Suspension and termination

8.1 The Platform may suspend a Shop immediately where continued operation would
breach law, infringe a third party's rights, or expose a Customer to harm.

8.2 Otherwise the Platform must give you 14 days' written notice of a
performance-based suspension, stating the Orders or Products relied on.

8.3 A suspended Shop's storefront returns "not found" to the public. **A
suspended Vendor's own dashboard continues to load**, so that you can see your
balance, your Orders and your dispute rights. A suspended Vendor retains access
to their own StoreMembership.

8.4 You may close your Shop at any time. Closing a Shop does not extinguish any
amount owed to the Platform and does not require Platform consent.

8.5 Termination does not extinguish accrued obligations. A balance outstanding
under section 5.4 survives termination and remains payable.

8.6 **Shop slugs are never recycled.** A closed or terminated Shop's slug is
retired permanently.

---

## 9. Data and confidentiality

9.1 The Platform holds Customer identity data, because the Platform is the
merchant of record and issues the receipt.

9.2 **You are not given Customer contact details.** You receive the minimum the
Platform needs to pack and hand off: a delivery name, a delivery phone number and
a delivery address for Orders addressed to you. You do not receive the Customer's
email address, their account history, their payment details, or their spend
anywhere on the Platform.

9.3 **You must not see any other Vendor's Customers or Orders.** You must not see
how much a Customer has spent on the Platform as a whole. Your visibility of a
Customer is limited to that Customer's Orders in your Shop.

9.4 You must keep Customer data you receive under section 9.2 confidential, must
use it only to fulfil that Order, and must delete it when the Order is complete.

9.5 You must not export, scrape, or attempt to enumerate the Platform or its
Customers.

9.6 The Platform may disclose Customer data where the law requires it, including
to a payment processor, a carrier, or a regulator or law enforcement authority.

---

## 10. Disputes, refunds and chargebacks

10.1 A dispute under this model is **always between one Shop and that Shop's
Customer.** There is no cross-Vendor arbitration and no cross-Vendor arbitrage.

10.2 The Platform decides Customer disputes. The Platform does not require the
Vendor's consent to refund a Customer.

10.3 A refund for one item of an Order is an ordinary event, not an exception. The
full flow, including the ledger impact, is specified in the platform
specification, Appendix A3.

10.4 Where an Order has already settled to your bank account and a refund is then
issued, the refund is recovered under section 5.4, from the next settlement, and
your next settlement balance is permitted to go negative.

10.5 You may dispute a refund or a chargeback on your dashboard in writing within
30 days, and the Platform will consider the dispute on the merits.

---

## 11. Warranties

11.1 You warrant that you have the right to sell every Product you list, that
every Product you list is as described, and that no Product infringes any
third party's rights.

11.2 You warrant that your registration details and your Settlement Account
details are accurate and are yours.

11.3 The Platform warrants that it will operate the Platform with reasonable skill
and care, and will not knowingly misappropriate your Settlement.

11.4 Except as expressly stated, the Platform is not given or implied and you do
not receive any other warranty, and the Platform's aggregate liability is limited
to the fees it has earned from your Shop in the 12 months before the claim.

---

## 12. Independent contractor

12.1 You are an independent contractor. You are not an employee, partner or agent
of the Platform.

12.2 You are responsible for your own taxes, and for any tax, social security,
pension or other statutory obligation arising from amounts the Platform settles to
you.

12.3 You are not authorised to bind the Platform.

---

## 13. Notices

13.1 Notices to the Platform go to the address in the signup form and to the
in-platform Vendor support channel.

13.2 Notices to a Vendor go to the email address on the Vendor's account, and are
deemed received 24 hours after sending, or on delivery if sent to a listed Shop
address.

---

## 14. General

14.1 **Versioning.** We will publish a version number and an effective date on
this document. The version in force for you is the version you accepted in the
activation flow. We will ask you to accept a new version before it applies.

14.2 **Severability.** If a provision is unenforceable, the rest of this document
still binds you.

14.3 **No waiver.** Failing to enforce a provision once is not a waiver of it.

14.4 **Assignment.** You may not assign this agreement. The Platform may assign it
on notice to you, including on a change of control of the Platform.

14.5 **Third parties.** No person other than a party has rights under this
document.

14.6 **Entire agreement.** This document, and the policies it references, are the
whole agreement between you and the Platform, and replace any earlier Vendor
terms.

14.7 **Entire agreement of the merchant relationship.** Nothing in a Product
listing, a Product description, a promotional message, or a message from an AI
chat assistant operating on the Platform modifies this document. A Product
description is not a term of this contract.

---

## SCHEDULE 1 — the activation state machine

| State | Meaning |
| --- | --- |
| `draft` | You are completing the application. Not visible to anyone, including Customers. |
| `submitted` | Application submitted. Awaiting the Platform's business review. Not visible. |
| `approved` | The Platform has approved the business. Awaiting payment account registration. Not visible. |
| `payout_setup_pending` | The Platform has asked the payment processor to register your Settlement Account. Not visible. |
| `active` | Live. Your Shop is public. You can take Orders. |
| `verification_failed` | The payment processor rejected your Settlement Account. Not visible. Correctable and re-submittable. |
| `suspended` | Previously active, now hidden from the public. Your dashboard still loads. |

Full transition table: platform specification, Appendix A2.

---

## SCHEDULE 2 — the money, in one table

| Line | Applies to | Borne by |
| --- | --- | --- |
| Product price (Goods Value) | The Order | Split to you and the Platform |
| Commission (one global %) | Goods Value only | The Platform |
| Delivery Fee | The Order | **The Platform, 100%** |
| Paystack transaction charges | The transaction | The Platform (see 5.5) |
| Customer refund | Goods Value and/or Delivery Fee | You, to the extent of Goods Value, via section 5.4 |
| Chargeback | The transaction | The Platform first, then recovered from you via section 5.4 |
| Negative next settlement balance | Your account | You; carried forward until zero |
| Reserve | — | **Does not exist in version 1.0** |
| Delayed payout | — | **Does not exist in version 1.0** |
| Automated clawback | — | **Does not exist in version 1.0** |

---

## SIGNATURE

**By signing, the Vendor confirms that it has read this document in full,
understands section 3 (the Platform is the merchant of record and bears the
chargeback), understands and authorises section 5.4 (deduction of refunds and
chargebacks, including a next settlement balance that is permitted to go
negative), and understands that version 1.0 contains no reserve, no delayed
payout and no automated clawback.**

| | |
| --- | --- |
| Terms version accepted | 1.0 |
| Effective date | 2026-10-01 |

**VENDOR**

| Field | Value |
| --- | --- |
| Legal business name | |
| Trading / brand name | |
| Shop slug | |
| Registration number (RC or CAC) | |
| Registered address | |
| Signatory full name | |
| Signatory role | |
| Email | |
| Phone | |
| Signature | |
| Date | |

**FOR THE PLATFORM — Olid Stores Ltd**

| Field | Value |
| --- | --- |
| Signed by | |
| Role | |
| Signature | |
| Date | |