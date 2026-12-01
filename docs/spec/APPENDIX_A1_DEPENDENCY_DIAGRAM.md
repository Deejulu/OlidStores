# SPEC APPENDIX A1 — Dependency Diagram

**Status:** Specification. Authoritative for the store-scoping model.
**Version:** 1.0 · **Effective:** 2026-10-01
**Applies to:** E-Stores multi-tenant platform, version 1 (single-vendor-per-checkout).

---

## A1.0 The one-line model

```
Store -> StoreMembership -> Product / Category -> Cart -> Order -> PaymentTransaction -> settlement
```

Read the chain left to right and every arrow is *ownership*: each thing on the
right belongs to exactly one thing on the left. There is exactly one `store`
foreign key on every scoped model, it is never nullable on a shop-owned record,
and it is the only thing that decides whose data it is.

**There is no `Checkout` model. There is no `PaymentGroup` model. There is no
`MultiVendorOrder`, no `OrderVendor` join, and no `PaymentGroupVendor`.** A
single checkout produces a single charge covering a single vendor, so one charge
is one order and the existing `PaymentTransaction.order` foreign key already
expresses the whole relationship. Do not add a node for it.

---

## A1.1 The dependency graph

```mermaid
graph TD
    U["CustomUser<br/>(identity, shared across platform)"]

    subgraph STORE["Store — the tenant root. One row per shop."]
        S["Store<br/>slug (PERMANENT, never recycled)<br/>status, is_listed (opt-in, default OFF)"]
        SM["StoreMembership<br/>store FK + user FK<br/>role: owner"]
    end

    subgraph TAXONOMY["Per-vendor taxonomy. NOT shared."]
        C["Category<br/>store FK"]
        P["Product<br/>store FK"]
        PV["ProductVariant<br/>via product.store"]
    end

    subgraph COMMERCE["Commerce. One order = one vendor."]
        CT["Cart<br/>store FK (BINDING)"]
        CI["CartItem<br/>via cart.store, product.store"]
        O["Order<br/>store FK"]
        OI["OrderItem<br/>via order.store, product.store"]
        PT["PaymentTransaction<br/>order FK (one charge = one order)"]
        SET["Settlement<br/>store FK + order FK"]
    end

    subgraph CROSS["The FOUR deliberately cross-store surfaces"]
        D["/shops/ directory<br/>lists SHOPS, not products"]
        ACC["Customer account area<br/>own orders, own wishlist"]
        SA["Super Admin oversight<br/>EXEMPT from cross-vendor rule"]
        CH["Platform chat pages"]
    end

    U -->|"membership, not role"| SM
    S -->|"1:N"| SM
    SM -->|"authorises every vendor action"| P
    SM -->|"authorises taxonomy edits"| C
    S -->|"owns"| C
    S -->|"owns"| P
    P --> PV
    S -->|"BINDING — set once, at cart creation"| CT
    CT --> CI
    P --> CI
    CT -->|"checkout, one store only"| O
    CI --> OI
    S -->|"owns"| O
    O --> OI
    O -->|"exactly one per charge"| PT
    O -->|"one settlement, one vendor"| SET

    D -.->|"cross-store BY DESIGN"| S
    ACC -.->|"cross-store BY DESIGN"| O
    SA -.->|"cross-store BY EXEMPTION"| S
    CH -.->|"cross-store BY DESIGN"| U

    classDef cross fill:#fff4e6,stroke:#e07b39,stroke-dasharray:4 3
    class D,ACC,SA,CH cross
```

---

## A1.2 ASCII view, for diffs and code review

```
                             CustomUser  (identity, shared)
                                  |
                                  | membership  (NOT a role value)
                                  v
 +------------------------------------------------------------------+
 | Store  <---------------------------- StoreMembership --------------+
 |  slug (permanent)                   store FK + user FK            |
 |  status        <-- authz -------->  role = owner (v1)             |
 |  is_listed (opt-in, OFF)                                             |
 +------------------------------------------------------------------+
     |            |                        |
     |            |                        +-- authorises products
     |            |                        +-- authorises categories
     |            |                        +-- authorises dashboard
     |            |
     |            +--owns--> Category (store FK)      [per-vendor]
     |            +--owns--> Product  (store FK)      [per-vendor]
     |                          |
     |                          +-- ProductVariant (no store FK; inherits
     |                              from product.store)
     |
     +--BINDING--> Cart (store FK)
                      |
                      +-- CartItem (cart FK + product FK;
                                    store is implied by both and the
                                    two MUST agree — mismatch is a bug)
                      |
                      v  checkout: ONE store only
                  Order (store FK)
                      |
                      +-- OrderItem (order FK + product FK)
                      |
                      +-- ONE per charge
                      |   PaymentTransaction (order FK)
                      |
                      +-- ONE per order
                          Settlement (store FK + order FK)
                                |
                                v
                          vendor's bank account
```

---

## A1.3 The `store` foreign keys, explicitly

This is the table to argue from. "Store FK" means the model has a field named
`store` that is a `ForeignKey` to the store model.

> **Verified against the landed `stores` app, 2026-09-30.** The `Store` schema has
> since shipped, so most of this table is now fact rather than specification.
> The two exceptions — `Cart` and `Settlement` — are called out and listed in
> A1.8, because they are load-bearing and currently missing.

| Model | Store FK | Nullable | Landed? | How scoping is enforced |
| --- | --- | --- | --- | --- |
| `Store` | — it *is* the root | n/a | **yes** | Resolved from the URL slug. Never from a query parameter. Has an `owner` FK for convenience; authorisation still comes from `StoreMembership` only. |
| `StoreMembership` | **yes — `store`** | **no** | **yes** | The **only** source of vendor authorisation. |
| `Category` | **yes — `store`** | **no** | **yes** | Per-vendor taxonomy. Confirmed: `UniqueConstraint(store, name)` and `UniqueConstraint(store, slug)`; global uniqueness dropped. |
| `Product` | **yes — `store`** | **no** | **yes** | Owning store of the product. |
| `ProductVariant` | no — inherits | n/a | yes | `variant.product.store`. Must never be queried independently of its product. |
| `Cart` | **should be — `store`** | see A1.5.6 | **NO — MISSING** | **The one hard gap.** `Cart` currently has only `user` and `session_key`. |
| `CartItem` | no — inherits | n/a | yes | `item.cart.store` and `item.product.store` must be equal. |
| `Order` | **yes — `store`** | **no** | **yes** | The vendor this order is settled to. One store, one order. |
| `OrderItem` | no — inherits | n/a | yes | `item.order.store` and `item.product.store` must be equal. |
| `PaymentTransaction` | **yes — `store`** (direct, denormalised) | **no** | **yes** | Denormalised from the order. Must be constrained equal to `txn.order.store`. |
| `Settlement` | **should be — `store`** | **no** | **NO — MISSING** | No ledger model exists yet. A negative balance needs a row to sit on. |
| `ChatConversation` | **yes — `store`** | **no** | **yes** | A chat page scoped to a shop stays scoped to that shop (A1.4.4). |
| `Activity` | yes — `store` | **yes**, `SET_NULL` | **yes** | Nullable by design: pre-store activity has no store. |

### A1.3.1 The invariant that must be enforced in code

For every line above that says "inherits", the rule is:

> **inherited store == explicit store, always, and a mismatch is a 500, not a
> silent re-parent.**

- `CartItem`: `cart.store_id == product.store_id`
- `OrderItem`: `order.store_id == product.store_id`
- `PaymentTransaction`: `txn.store_id == txn.order.store_id` — **this one is
  denormalised, so it is two sources of truth and needs a constraint or a
  check, not just a convention.**
- `Cart`: a Cart is bound to a store at creation and **cannot be re-bound**
  (A1.5).

### A1.3.2 The gap that matters most

`Cart.store` does not exist. Everything in A1.5 — the binding rule, the
immutability, the refusal to add a cross-store item, the guest cart surviving
login, the checkout re-assertion — depends on it, and none of it is enforceable
today. A cart today is a bag of products with no shop on it, which means a
customer *can* currently add items from two shops to one cart, and checkout has
nothing to derive `order.store` from beyond the product of the first item.

**This is the single schema change the rest of the specification is waiting on.**
It is listed again in A1.8 Q1 and Q2 for routing.

---

## A1.4 What is deliberately cross-store

Exactly four surfaces cross the store boundary. Nothing else may.

| # | Surface | URL shape | Why it crosses | What it may NOT expose |
| --- | --- | --- | --- | --- |
| 1 | **Vendor directory** | `/shops/` | It is a directory *of shops*, not of products. | No Product, no Price, no Category, no Customer, no Order. Brand name + shop URL only, opt-in only. |
| 2 | **Customer account area** | `/accounts/…` | It is the Customer's **own** data. | It must never render inside a shop-scoped page. It must never show one shop's data rendered under another shop's branding. No vendor ever sees it. |
| 3 | **Super Admin oversight** | `/admin/`, `/admin-dashboard/` | Exempt by decision. David sees every shop, order, payment and metric. | Every access is audit-logged. Never exposed to a vendor or a customer. |
| 4 | **Platform chat pages** | `/chat/…` | Support and the AI assistant are platform-wide. | Must not be used to leak cross-store product data. A chat page scoped to one shop stays scoped to that shop. |

**Everything else is store-scoped.** If you cannot name the store a row of data
belongs to, the query is wrong.

### A1.4.1 Cross-vendor arbitrage does not exist

There is no surface at which a Customer can hold a cart across two shops, no
checkout that fans out to N orders, and no mechanism by which a dispute involves
two shops. One Customer, one Shop, one charge, one order, one dispute. This is a
consequence of the model, not a policy — there is no code path to disable.

---

## A1.5 Cart binding to a store — the rule, in full

The `Cart` is where the store boundary becomes physical. It is the point at which
"one customer, one vendor per checkout" stops being a UI convention and starts
being a schema constraint.

1. A cart is created with `store` set, derived from the shop URL the customer
   added the first item from.
2. **`cart.store` is immutable.** There is no re-binding operation, no admin
   action that moves a cart between stores, and no view that reads `store` from
   the request to override it.
3. **Adding an item from a different store is refused.** The add-to-cart view
   compares `product.store_id` with `cart.store_id`. On mismatch it returns a
   **404**, not a 403, and not a redirect, and it does not add the item.
4. **A guest cart carries its store across sessions.** The store binding is a
   column on `Cart`, not a session attribute, so it survives the anonymous →
   login transition without being re-derived from a URL the customer no longer
   has.
5. **Checkout re-asserts the binding.** Checkout derives the order's store from
   `cart.store`. It never derives it from a form field, a hidden input, or the
   referrer. A cart whose store has since been suspended or delisted fails
   checkout rather than creating an order for an inactive shop.
6. **Empty carts are exempt.** A cart with no items carries a null store rather
   than a guessed one. The binding is assigned on the first item, not at
   creation.

> **Schema dependency — NOW A REAL GAP.** Points 1–6 require `Cart.store`, which
> does not exist yet (A1.3.2). Until it lands, none of these rules can be
> enforced: a cart has no shop on it, so a customer can currently add items from
> two shops to one cart and checkout has nothing reliable to derive
> `order.store` from.
>
> If the landed column is nullable, rule 6 stands as written: an empty cart
> carries a null store rather than a guessed one, and the binding is assigned on
> the first item. If it is non-nullable, create the cart lazily at first
> add-to-cart and drop the "empty carts are exempt" allowance. The rest of this
> appendix is unchanged either way.

---

## A1.6 Settlement, the last node in the chain

`Settlement` is the last node because it is the only node where the platform and
the vendor have money rather than data.

```
PaymentTransaction (order.store)
        |
        |  goods value only, delivery fee excluded before this point
        v
gross_goods_value
        |
        |  ONE global commission percentage, set by the admin,
        |  no per-vendor override
        v
platform_commission
        |
        v
vendor_share  ----> split to the vendor's Paystack subaccount automatically
```

**Ledger entries that attach to a Settlement**, all of them store-scoped, all of
them itemised on the vendor's dashboard, all of them permitted to drive the
balance negative:

| Entry | Direction | Trigger |
| --- | --- | --- |
| `commission` | reduces | Every settled order |
| `refund` | reduces | Platform refunds a Customer (A3) |
| `chargeback` | reduces | Issuer disputes a charge (A3) |
| `platform_fee_bearer_note` | informational | Documents that Paystack charges are borne by the Platform, not deducted here |

**Not present in version 1:** `reserve`, `payout_schedule`, `delayed_payout`,
`clawback`. There is no reserve and no delayed payout and no automated clawback.
Funds settle to the vendor's subaccount as the payment processor's normal
settlement cycle runs. Any recovery of a refund or a chargeback is an explicit
itemised ledger entry, visible to the vendor, applied against the next
settlement — **and the next settlement balance is permitted to go negative.**

---

## A1.7 Things this appendix deliberately does not contain

- A `Checkout` or `PaymentGroup` node. It does not exist. Do not add one.
- An N-order fan-out from one charge. It does not exist and cannot.
- A shared/global `Category`. Categories are per-vendor in v1.
- A `business_owner` role value on the user account. It does not exist and never
  will. Authorisation is `StoreMembership` and only `StoreMembership`.
- A reserve, a payout schedule, or an automated clawback.
- Cross-vendor product search. There is none.
- A cart that can hold items from two shops.

---

## A1.8 Open schema questions

**Answered by the landed `stores` app, 2026-09-30.** Kept rather than deleted, so
the reasoning behind the shipped shape is not lost.

| # | Question | Answer | Verdict |
| --- | --- | --- | --- |
| Q1 | Is `Cart.store` nullable? | **It does not exist.** | **OPEN — blocking.** A1.5 is unenforceable until it lands. Nullable would let an empty cart have no store (rule 6); non-nullable would mean creating the cart lazily at first add. Either works with the rest of A1.5. |
| Q2 | Does `Settlement` exist as a model? | **No.** | **OPEN.** A negative settlement balance needs a row to sit on (A3.5.1). |
| Q3 | Does `Store` carry a `status` duplicating A2? | Yes — `StoreStatus` TextChoices. | **CLOSED.** The seven values match A2 exactly: `draft`, `submitted`, `approved`, `payout_setup_pending`, `active`, `verification_failed`, `suspended`. A2 is authoritative for the transitions; `StoreStatus` for the values. They agree today and a test should keep them agreeing. |
| Q4 | The directory opt-in flag name? | `Store.is_listed_in_directory`, `default=False`, `db_index=True`. | **CLOSED.** Matches "opt-in, default OFF". |
| Q5 | Is `Category.slug` unique per store? | Both, per store. | **CLOSED.** `UniqueConstraint(store, name)` + `UniqueConstraint(store, slug)`; `Category.name.unique` is now `False`. Global uniqueness dropped as A1.3 required. |
| Q6 | Do `CartItem`/`OrderItem` need a denormalised `store`? | **No — and this is now settled by precedent.** `PaymentTransaction` *does* carry a direct `store`; `CartItem` and `OrderItem` do not. | **ANSWERED BY PRECEDENT.** The landed design denormalises where the model is queried on its own (payments, orders) and inherits where it is always reached through its parent (cart items, order items). |
| Q7 | Is `Settlement.store` denormalised from `Order.store`? | n/a — no model. | **OPEN**, blocked on Q2. When it lands, follow the `PaymentTransaction` precedent: carry `store` directly **and** constrain it equal to `order.store`. |
| Q8 | Is `Store.owner` a second authorisation route? | `Store.owner` is a FK; `StoreMembership` is the only authorisation source. | **CONFIRMED CORRECT.** `StoreMembership`'s own docstring says it is the only source. `Store.owner` records who registered the shop; it must not be consulted for authorisation, or the "StoreMembership only" rule quietly becomes two rules. Worth a test. |