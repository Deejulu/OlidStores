# SPEC APPENDIX A4 — Four-Actor Scoping Test Matrix

**Status:** Specification. This is the document an executable test module will be
written from. It is **exhaustive**: one row per endpoint or per surface.
**Version:** 1.0 · **Effective:** 2026-10-01

> **This is a document, not tests.** The executable matrix is written in a later
> section, once the scoping layer exists. Writing it now would require the
> scoping layer to exist and would turn the build red.

---

## A4.0 The four actors

| Actor | Definition | Determined by |
| --- | --- | --- |
| **ANONYMOUS** | No authenticated session. | `request.user.is_anonymous` |
| **CUSTOMER** | Authenticated, holds an account, holds **no** `StoreMembership` on the URL's shop. | `is_authenticated and not StoreMembership(user, store)` |
| **VENDOR** | Authenticated, holds an **active** `StoreMembership` on the URL's shop. | `StoreMembership(user, store).is_active` |
| **SUPER ADMIN** | `request.user.is_superuser` (David). | `is_superuser` |

**A person may be a CUSTOMER on one shop and a VENDOR on another.** The same
account acting in a shop where they have no membership is a CUSTOMER **for that
shop**, whatever they are elsewhere. Membership is per-store, never global.

There is **no fifth actor.** There is no `business_owner`. There is no role value
on the account that grants vendor authority anywhere (E1 §4.1).

---

## A4.1 The result vocabulary

Every cell in the four actor columns is exactly one of these codes. No prose
inside a cell.

| Code | Meaning |
| --- | --- |
| `200` | **200 OK.** Body contains **only** rows belonging to the URL's store (or, on rows marked **CROSS-STORE**, only rows belonging to the requesting actor). |
| `200-SELF` | **200 OK.** Body contains **only** the requesting customer's own rows. Used on the account area, which is CROSS-STORE. |
| `200-JSON` | **200 OK**, JSON response, same scoping guarantee as `200`. |
| `404` | **404 Not Found.** **NEVER 403.** Does not confirm the object exists, does not confirm the shop exists. Used for **every** store-scoping failure and for **every** authenticated-but-not-permitted failure on a store-scoped or vendor-scoped surface. |
| `302-LOGIN` | **302** to the login page. No store data anywhere in the body, including the redirect target's `next` parameter. |
| `302-HOME` | **302** away with no store data. Used where the actor has no legitimate session on this surface. |
| `405` | **405 Method Not Allowed.** |
| `SKIP` | Not an actor-driven surface (webhooks, robots.txt). |

### A4.1.1 The 404-never-403 rule, stated once, binding everywhere

> If the result of a request depends on the store, and the request is not
> entitled to the store's data, the response is **404**.

This includes all of the following, none of which is 403:

- an object that exists in another store;
- an object that exists in **this** store but is soft-deleted or inactive;
- a shop that is `draft`, `submitted`, `approved`, `payout_setup_pending`,
  `verification_failed` or `suspended`;
- a shop that is `active` but not opted in to directory listing, when reached
  through the directory;
- a vendor-dashboard route for a shop the actor has no active membership on,
  **including when the actor is a vendor of a different shop**;
- a store-scoped surface requested by a customer with no membership there;
- a Super-Admin-only surface requested by an authenticated non-superuser.

**403 appears nowhere in this matrix.** Django's own `admin/` login redirect is
out of scope and keeps its existing behaviour.

**Rationale.** A 403 says "this exists and you may not have it". That is a
confirmation of existence, which is itself a leak: a suspended shop is a
competitor that may still be trading, and a draft shop reveals a launch
pipeline. A 404 is the only response that leaks nothing.

---

## A4.2 The four cross-store surfaces, and only these four

| # | Surface | Marker used in the matrix | Why it is allowed |
| --- | --- | --- | --- |
| **1** | `/shops/` vendor directory | **CROSS-STORE 1** | Lists **shops**, not products. Brand name + shop URL, opt-in only. |
| **2** | `/accounts/**` customer account area | **CROSS-STORE 2** | The customer's **own** data. Never rendered inside a shop-scoped page. |
| **3** | `/admin-dashboard/**` + `/admin/` Super Admin oversight | **CROSS-STORE 3** | Exempt by decision. Every access audit-logged. |
| **4** | `/chat/**` platform chat | **CROSS-STORE 4** | Platform-wide support surface. |

> **There is no fifth cross-store surface. Nothing else may be cross-store.**
> In particular there is **no cross-vendor product search**, **no cross-store
> cart**, and **no global product listing**.

---

## A4.3 The matrix

`S` = the store named in the URL. Where the URL has no store, the column reads
`—`.

### A4.3.1 Public storefront

| # | URL pattern | Owning model | Owning store | ANONYMOUS | CUSTOMER | VENDOR | SUPER ADMIN |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1.1 | `/shops/` | `Store` (listed, `is_listed=True`) | **CROSS-STORE 1** | `200` — active + opted-in shops only. Brand name + URL only. No product, no price, no category, no customer, no order, no phone, no email unless separately opted in. Never a draft/suspended/unlisted shop. | `200` — same as anonymous | `200` — same as anonymous. Own shop included whether or not opted in, flagged as "your shop" | `200` — **CROSS-STORE 3**, every shop incl. unlisted and suspended, flagged, audit-logged |
| 1.2 | `/shops/<slug>/` | `Store` | `S` | `200` — `S` must be `active`. **404** if draft, submitted, approved, payout_setup_pending, verification_failed or suspended. Body contains only `S`'s products | `200` — same | `200` — same | `200` — CROSS-STORE 3, audit-logged |
| 1.3 | `/shops/<slug>/?page=N` | `Product` | `S` | `200` — `S`'s products only | `200` | `200` | `200` — CROSS-STORE 3, audit-logged |
| 1.4 | `/shops/<slug>/category/<category_slug>/` | `Category`, `Product` | `S` | `200` — `category.store_id == S` **and** `product.store_id == S`. **404** if the category slug resolves in another store | `200` | `200` | `200` — CROSS-STORE 3, audit-logged |
| 1.5 | `/shops/<slug>/product/<product_slug>/` | `Product` | `S` | `200` — `product.store_id == S`. **404** if the slug resolves in another store, and **404** if the product is inactive even when its store is active | `200` | `200` | `200` — CROSS-STORE 3, audit-logged |
| 1.6 | `/shops/<slug>/product/<product_slug>/variants/` | `ProductVariant` | `S` via `product.store` | `200` — variants of `S`'s product only | `200` | `200` | `200` — CROSS-STORE 3, audit-logged |
| 1.7 | `/shops/<slug>/product/<int:pk>/quick-view/` | `Product` | `S` | `200-JSON` — `product.store_id == S`, else **404**. Must not include `S`'s other products | `200-JSON` | `200-JSON` | `200-JSON` — CROSS-STORE 3, audit-logged |
| 1.8 | `/shops/<slug>/product/<slug>/review/` (POST) | `ProductReview` | `S` via `product.store` | `302-LOGIN` | `200` — review written against `S`'s product. **404** for another store's product | `200` — same | `200` — CROSS-STORE 3, audit-logged |
| 1.9 | `/shops/<slug>/review/<int:review_id>/helpful/` (POST) | `ProductReview` | `S` via `review.product.store` | `302-LOGIN` | `200` — review must belong to `S`, else **404** | `200` | `200` — CROSS-STORE 3, audit-logged |
| 1.10 | `/shops/<slug>/search/?q=` | `Product` | `S` | `200` — **shop-scoped search only.** `product.store_id == S` in the query, not filtered afterwards | `200` | `200` | `200` — CROSS-STORE 3, audit-logged |
| 1.11 | `/search/?q=` (bare global search) | `Product` | — | `200` — **empty result set**, or `302` to `/shops/`. **Must never return products from more than one store. There is no cross-vendor product search** | `200` — empty / `302` | `200` — empty / `302` | `200` — CROSS-STORE 3, may span stores, audit-logged |
| 1.12 | `/sitemap.xml` | `Store`, `Product`, `Category` | all listed stores | `200` — URLs for **active + opted-in shops only**. **Must not** list a draft, submitted, approved, payout_setup_pending, verification_failed or suspended shop, and **must not** list a product under any such shop | `200` — same | `200` — same | `200` — CROSS-STORE 3, audit-logged |
| 1.13 | `/robots.txt` | — | — | `200` — static text, no store data | `200` | `200` | `200` |
| 1.14 | breadcrumbs on 1.2–1.10 | `Category` | `S` | `200` — `S`'s own taxonomy only. Never another store's category names | `200` | `200` | `200` — CROSS-STORE 3, audit-logged |
| 1.15 | "You may also like" on 1.5 | `Product` | `S` | `200` — **`product.store_id == S`**. A recommendation block must never surface another store's product, not even one in the same category, because categories are per-vendor | `200` | `200` | `200` — CROSS-STORE 3, audit-logged |
| 1.16 | "Customers also viewed" on 1.5 | `Product` | `S` | `200` — **`product.store_id == S`**. Same rule as 1.15 | `200` | `200` | `200` — CROSS-STORE 3, audit-logged |
| 1.17 | `/shop/` (legacy single-shop listing) | `Product` | — | `302` to `/shops/`. **Must not** render a merged product listing | `302` | `302` | `200` — CROSS-STORE 3, may span stores, audit-logged |

### A4.3.2 Cart and checkout

| # | URL pattern | Owning model | Owning store | ANONYMOUS | CUSTOMER | VENDOR | SUPER ADMIN |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2.1 | `/cart/` | `Cart` | `cart.store` = `S` | `200` — the session's cart. Empty or `S`-bound only. **Never a second store's items.** If the session cart is bound to another store, `302` to that shop's URL — **not** a merged cart | `200` — the user's cart, same rule | `200` — the vendor's own customer cart. A vendor placing an order buys from themselves, same as anyone | `200` — CROSS-STORE 3, own cart only, audit-logged |
| 2.2 | `/cart/add/` (POST) | `Cart`, `CartItem` | `cart.store` | `200` — item added only when **`product.store_id == cart.store_id`**. On mismatch: **404**, item not added, cart unchanged. Anonymous cart is bound to the product's store on first item | `200` — same rule | `200` — same | `200` — CROSS-STORE 3, same rule, audit-logged |
| 2.3 | `/cart/bulk_add/` (POST) | `Cart`, `CartItem` | `cart.store` | `200` — **every** item must match `cart.store`. **All-or-nothing**: if any item is another store's, the whole request is **404** and the cart is unchanged. No partial add | `200` — same | `200` — same | `200` — CROSS-STORE 3, same rule, audit-logged |
| 2.4 | `/cart/update/` (POST) | `CartItem` | `cart.store` | `200` — quantity update only on items already in this store's cart. An item id from another store's cart is **404** | `200` | `200` | `200` — CROSS-STORE 3, audit-logged |
| 2.5 | `/cart/validate/` (POST) | `Cart`, `Product` | `cart.store` | `200` — validates prices and stock **within `S` only**. Never validates another store's items | `200` | `200` | `200` — CROSS-STORE 3, audit-logged |
| 2.6 | `/cart/checkout/` (GET/POST) | `Order` | `cart.store` = `S` | `200` — creates **one** `Order` with `order.store = cart.store`, **one** charge, **one** `PaymentTransaction`. Order store is derived from `cart.store` **only** — never from a form field, hidden input or referrer. If `S` is no longer `active`: **404** | `200` — same | `200` — same | `200` — CROSS-STORE 3, same rule, audit-logged |
| 2.7 | `/checkout/` (legacy alias) | `Order` | `cart.store` | Identical to 2.6 | Identical to 2.6 | Identical to 2.6 | Identical to 2.6 |
| 2.8 | Paystack split on charge | `PaymentTransaction` | `order.store` | — | — | — | One charge → **one** `PaymentTransaction` → **one** `order` FK → **one** store. **No `PaymentGroup`, no N-order fan-out.** Structural, not testable at the URL layer; tested at the webhook layer (5.1) and by the live split test |

### A4.3.3 Customer account area — **CROSS-STORE 2**

Every row here is the customer's **own** data and therefore spans stores. The
binding constraint is not "one store" but **"never rendered inside a shop-scoped
page"** (A4.4.1).

| # | URL pattern | Owning model | Owning store | ANONYMOUS | CUSTOMER | VENDOR | SUPER ADMIN |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 3.1 | `/accounts/dashboard/` | `Order`, `Wishlist` | **CROSS-STORE 2** | `302-LOGIN` | `200-SELF` — own orders across all stores. Each row shows which shop it was placed with, as a **link to that shop**, never rendered under another shop's branding | `200-SELF` — own customer orders. **A vendor acting as a customer sees only their own**, never their Shop's customers | `200` — CROSS-STORE 3, any customer's, audit-logged |
| 3.2 | `/accounts/orders/` | `Order` | **CROSS-STORE 2** | `302-LOGIN` | `200-SELF` — own orders from all stores | `200-SELF` — own orders only | `200` — CROSS-STORE 3, audit-logged |
| 3.3 | `/accounts/orders/<int:order_id>/` | `Order` | `order.store` | `302-LOGIN` | `200-SELF` — **own** order, **any** store. Another customer's order id → **404** | `200-SELF` — same | `200` — CROSS-STORE 3, audit-logged |
| 3.4 | `/cart/order/<int:order_id>/` | `Order` | `order.store` | `302-LOGIN` | `200-SELF` — same as 3.3 | `200-SELF` | `200` — CROSS-STORE 3, audit-logged |
| 3.5 | `/cart/history/` | `Order` | **CROSS-STORE 2** | `302-LOGIN` | `200-SELF` | `200-SELF` | `200` — CROSS-STORE 3, audit-logged |
| 3.6 | `/cart/order/<id>/confirmation/<uuid:token>/` | `Order` | `order.store` | `200` — **token-gated.** A correct token grants access with no login. The token is per-order and unguessable. A token that belongs to another order → **404** | `200-SELF` | `200-SELF` | `200` — CROSS-STORE 3, audit-logged |
| 3.7 | `/cart/order/<id>/confirmation/<uuid:token>/pdf/` | `Order` | `order.store` | `200` — same token gate | `200-SELF` | `200-SELF` | `200` — CROSS-STORE 3, audit-logged |
| 3.8 | `/accounts/wishlist/` | `Wishlist` | **CROSS-STORE 2** | `302-LOGIN` | `200-SELF` — own wishlist across stores. **Items for shops that are no longer `active` render as unavailable, with the name retained. A wishlist must not leak a suspended shop's product description or price** | `200-SELF` | `200` — CROSS-STORE 3, audit-logged |
| 3.9 | `/accounts/wishlist/add/` (POST) | `Wishlist` | `product.store` | `302-LOGIN` | `200` — own wishlist, any store | `200` | `200` — CROSS-STORE 3, audit-logged |
| 3.10 | `/accounts/wishlist/remove/` (POST) | `Wishlist` | `product.store` | `302-LOGIN` | `200` — own wishlist only | `200` | `200` — CROSS-STORE 3, audit-logged |
| 3.11 | `/accounts/profile/` | `Profile` | — (own data) | `302-LOGIN` | `200-SELF` | `200-SELF` | `200` — CROSS-STORE 3, audit-logged |
| 3.12 | `/accounts/addresses/` + `edit/<pk>` + `delete/<pk>` | `Profile` address | — (own data) | `302-LOGIN` | `200-SELF` — own addresses. Another user's address id → **404** | `200-SELF` | `200` — CROSS-STORE 3, audit-logged |
| 3.13 | `/accounts/activity/` | `Activity` | — (own data) | `302-LOGIN` | `200-SELF` — own activity log. **Must not** reveal activity on other shops beyond the shop name** | `200-SELF` | `200` — CROSS-STORE 3, audit-logged |
| 3.14 | `/accounts/notifications/` | `Notification` | — (own data) | `302-LOGIN` | `200-SELF` | `200-SELF` | `200` — CROSS-STORE 3, audit-logged |
| 3.15 | `/accounts/feedback/` (POST) | `Feedback` | — (own data) | `302-LOGIN` | `200` | `200` | `200` — CROSS-STORE 3, audit-logged |
| 3.16 | `/accounts/password/change/` | — | — | `302-LOGIN` | `200` | `200` | `200` |
| 3.17 | `/accounts/login/`, `/logout/`, `/signup/`, `/password-reset/`, `/recovery/` | — | — | `200` / `302-LOGIN` | `200` / `302-HOME` | `200` / `302-HOME` | `200` |
| 3.18 | `/accounts/help/` | — | — | `200` | `200` | `200` | `200` |

### A4.3.4 Vendor dashboard — store-scoped, membership-gated

All rows carry the constraint: **the shop's own storefront is 404 while the shop
is not `active`, but the vendor's own dashboard still loads while the shop is
`suspended`** (A4.4.2).

| # | URL pattern | Owning model | Owning store | ANONYMOUS | CUSTOMER | VENDOR | SUPER ADMIN |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 4.1 | `/shops/<slug>/dashboard/` | `StoreMembership` | `S` | `302-LOGIN` | **404** — no membership on `S`. Must not confirm the shop exists | `200` — **loads while `S` is suspended.** Shows a suspension banner, order history, settlement balance, dispute rights. Shows **no** storefront preview for the suspended shop | `200` — CROSS-STORE 3, audit-logged |
| 4.2 | `/shops/<slug>/dashboard/products/` | `Product` | `S` | `302-LOGIN` | **404** | `200` — **`product.store_id == S` only.** `404` for another store's product | `200` — CROSS-STORE 3, audit-logged |
| 4.3 | `/shops/<slug>/dashboard/products/add/` | `Product` | `S` | `302-LOGIN` | **404** | `200` — new product created with `store = S`, from the URL. **Never** from a form field | `200` — CROSS-STORE 3, audit-logged |
| 4.4 | `/shops/<slug>/dashboard/products/<pk>/edit/` | `Product` | `S` | `302-LOGIN` | **404** | `200` — `product.store_id == S`, else **404** | `200` — CROSS-STORE 3, audit-logged |
| 4.5 | `/shops/<slug>/dashboard/products/<pk>/delete/` | `Product` | `S` | `302-LOGIN` | **404** | `200` — `product.store_id == S`, else **404** | `200` — CROSS-STORE 3, audit-logged |
| 4.6 | `/shops/<slug>/dashboard/products/<pk>/toggle/` | `Product` | `S` | `302-LOGIN` | **404** | `200` — `product.store_id == S`, else **404** | `200` — CROSS-STORE 3, audit-logged |
| 4.7 | `/shops/<slug>/dashboard/categories/` | `Category` | `S` | `302-LOGIN` | **404** | `200` — **`category.store_id == S` only.** Categories are per-vendor; another store's category name must never appear | `200` — CROSS-STORE 3, audit-logged |
| 4.8 | `/shops/<slug>/dashboard/categories/add/` | `Category` | `S` | `302-LOGIN` | **404** | `200` — created with `store = S`. A category slug already used in `S` is a validation error; a slug used in another store is fine | `200` — CROSS-STORE 3, audit-logged |
| 4.9 | `/shops/<slug>/dashboard/categories/<pk>/edit/` | `Category` | `S` | `302-LOGIN` | **404** | `200` — `category.store_id == S`, else **404** | `200` — CROSS-STORE 3, audit-logged |
| 4.10 | `/shops/<slug>/dashboard/categories/<pk>/delete/` | `Category` | `S` | `302-LOGIN` | **404** | `200` — `category.store_id == S`, else **404** | `200` — CROSS-STORE 3, audit-logged |
| 4.11 | `/shops/<slug>/dashboard/orders/` | `Order` | `S` | `302-LOGIN` | **404** | `200` — **`order.store_id == S` only.** `404` for another store's order id | `200` — CROSS-STORE 3, audit-logged |
| 4.12 | `/shops/<slug>/dashboard/orders/ajax/` (POST) | `Order` | `S` | `302-LOGIN` | **404** | `200-JSON` — `order.store_id == S`, else **404** | `200-JSON` — CROSS-STORE 3, audit-logged |
| 4.13 | `/shops/<slug>/dashboard/orders/<pk>/` | `Order`, `OrderItem` | `S` | `302-LOGIN` | **404** | `200` — `order.store_id == S`, else **404**. Fields limited to A4.4.4 | `200` — CROSS-STORE 3, audit-logged |
| 4.14 | `/shops/<slug>/dashboard/customers/` | `Order` (distinct customers) | `S` | `302-LOGIN` | **404** | `200` — **only** customers who have ordered from `S`. Fields limited to A4.4.4. **Never** an email. **Never** any platform-wide spend. **Never** a customer who has not ordered from `S` | `200` — CROSS-STORE 3, audit-logged |
| 4.15 | `/shops/<slug>/dashboard/customers/<pk>/` | `Order` | `S` | `302-LOGIN` | **404** | `200` — customer must have an order in `S`, else **404** | `200` — CROSS-STORE 3, audit-logged |
| 4.16 | `/shops/<slug>/dashboard/settlements/` | `Settlement` | `S` | `302-LOGIN` | **404** | `200` — **`settlement.store_id == S` only.** **Balance rendered verbatim, including a negative value.** Itemised entries: order number, type, amount, reason, date, `applied`/`disputed` | `200` — CROSS-STORE 3, audit-logged |
| 4.17 | `/shops/<slug>/dashboard/settlements/<pk>/dispute/` (POST) | `Settlement` entry | `S` | `302-LOGIN` | **404** | `200` — entry must belong to `S`, else **404**. Flags `disputed`, does **not** remove the entry. 30-day window | `200` — CROSS-STORE 3, audit-logged |
| 4.18 | `/shops/<slug>/dashboard/payments/` | `PaymentTransaction` | `S` via `order.store` | `302-LOGIN` | **404** | `200` — transactions whose `order.store_id == S` | `200` — CROSS-STORE 3, audit-logged |
| 4.19 | `/shops/<slug>/dashboard/branding/` (GET/POST) | `Store` | `S` | `302-LOGIN` | **404** | `200` — edits `S` only. **Slug is not editable** | `200` — CROSS-STORE 3, audit-logged |
| 4.20 | `/shops/<slug>/dashboard/payout-account/` (GET/POST) | bank detail on `Store` | `S` | `302-LOGIN` | **404** | `200` — `S` only. Bank account number renders **masked** except to the shop's `owner` | `200` — CROSS-STORE 3, audit-logged |
| 4.21 | `/shops/<slug>/dashboard/kyc/` | KYC document | `S` | `404` | `404` — **must never reach a private KYC or bank document** | `200` — `owner` only, `S` only | `200` — CROSS-STORE 3, audit-logged |
| 4.22 | `/shops/<slug>/dashboard/settings/` | `Store` | `S` | `302-LOGIN` | **404** | `200` — `S` only. Directory opt-in (`is_listed`) and contact-disclosure opt-ins live here, both defaulting **OFF** | `200` — CROSS-STORE 3, audit-logged |
| 4.23 | `/shops/<slug>/dashboard/members/` | `StoreMembership` | `S` | `302-LOGIN` | **404** | `200` — `S`'s memberships only. **No other shop's memberships, ever** | `200` — CROSS-STORE 3, audit-logged |
| 4.24 | Vendor A's dashboard URL, as Vendor B | `StoreMembership` | `S` = A | `302-LOGIN` | **404** | **404** — Vendor B has no membership on A. **A 403 here would confirm that A's shop and dashboard exist** | `200` — CROSS-STORE 3, audit-logged |
| 4.25 | Customer's URL, as a Vendor of an unrelated shop | — | — | `302-LOGIN` | **404** | **404** — no membership. Must not render inside a shop-scoped page (A4.4.1) | `200` — CROSS-STORE 3, audit-logged |

### A4.3.5 Super Admin oversight — **CROSS-STORE 3**

Every row in this block is audit-logged. **Audit logging is part of the expected
result**, not an optional extra: an unaudited access is a failure.

| # | URL pattern | Owning model | Owning store | ANONYMOUS | CUSTOMER | VENDOR | SUPER ADMIN |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 5.1 | `/admin/` | all | **CROSS-STORE 3** | `302-LOGIN` | **404** — never reveal that the admin exists in a way that confirms content | **404** | `200` — audit-logged |
| 5.2 | `/admin-dashboard/` | `Store`, `Order`, `PaymentTransaction` | **CROSS-STORE 3** | `302-LOGIN` | **404** | **404** — a vendor is never an admin | `200` — every shop, order, payment and metric in one place. **Audit-logged** |
| 5.3 | `/admin-dashboard/products/` and `products/<pk>/…` | `Product` | **CROSS-STORE 3** | `302-LOGIN` | **404** | **404** | `200` — any store's product. **Audit-logged** |
| 5.4 | `/admin-dashboard/categories/` and `categories/<pk>/…` | `Category` | **CROSS-STORE 3** | `302-LOGIN` | **404** | **404** | `200` — any store's category. **Audit-logged** |
| 5.5 | `/admin-dashboard/orders/`, `orders/<pk>/`, `orders/ajax/`, `orders/pending/` | `Order` | **CROSS-STORE 3** | `302-LOGIN` | **404** | **404** | `200` — every order across every store, including soft-deleted. **Audit-logged** |
| 5.6 | `/admin-dashboard/payments/`, `payments/<reference>/`, `…/print/` | `PaymentTransaction` | **CROSS-STORE 3** | `302-LOGIN` | **404** | **404** | `200` — every payment across every store. **Audit-logged** |
| 5.7 | `/admin-dashboard/customers/`, `customers/<pk>/` | `CustomUser` | **CROSS-STORE 3** | `302-LOGIN` | **404** | **404** | `200` — every customer, including platform-wide spend, which no vendor may see. **Audit-logged** |
| 5.8 | `/admin-dashboard/analytics/`, `recompute/` | metrics | **CROSS-STORE 3** | `302-LOGIN` | **404** | **404** | `200` — cross-store aggregates. **Audit-logged** |
| 5.9 | `/admin-dashboard/content/` | `SiteContent` | — | `302-LOGIN` | **404** | **404** | `200` — audit-logged |
| 5.10 | `/admin-dashboard/chat/`, `chat/<pk>/`, `chat/<pk>/poll/`, `chat/auto-replies/` | `ChatConversation` | **CROSS-STORE 3 + 4** | `302-LOGIN` | **404** | **404** | `200` — audit-logged |
| 5.11 | `/admin-dashboard/feedback/`, `notifications-admin/` | `Feedback`, `Notification` | — | `302-LOGIN` | **404** | **404** | `200` — audit-logged |
| 5.12 | `/admin-dashboard/delivery/**` | delivery config | — | `302-LOGIN` | **404` | **404** | `200` — platform-level, audit-logged |
| 5.13 | Store activation actions (approve / reject / start payout setup / suspend / reinstate) | `Store` | **CROSS-STORE 3** | `302-LOGIN` | **404** | **404** | `200` — routes through `paystack/activation.py` (A2.7). Every transition **audit-logged** with actor, event and reason |
| 5.14 | Global commission setting | `SiteContent` / settings | — | `302-LOGIN` | **404** | **404** | `200` — **one global value, no per-vendor override exists**. **Audit-logged** |
| 5.15 | `/cart/paystack/webhook/` | `PaymentTransaction` | `order.store` | `SKIP` | `SKIP` | `SKIP` | Unauthenticated by signature, not by session. **A webhook for order of store `S` may only write to `S`'s rows.** Invalid signature → `SKIP`/rejected. Replay of an already-applied reference → acknowledged but **no second state change** (A2.6) |

### A4.3.6 Platform chat — **CROSS-STORE 4**

| # | URL pattern | Owning model | Owning store | ANONYMOUS | CUSTOMER | VENDOR | SUPER ADMIN |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 6.1 | `/chat/start/` (POST) | `ChatConversation` | **CROSS-STORE 4** | `200` — own anonymous conversation | `200` | `200` | `200` — CROSS-STORE 3, audit-logged |
| 6.2 | `/chat/send/` (POST) | `ChatMessage` | **CROSS-STORE 4** | `200` | `200` | `200` | `200` — CROSS-STORE 3, audit-logged |
| 6.3 | `/chat/poll/<int:conv_id>/` | `ChatConversation` | **CROSS-STORE 4** | `200` — **own** conversation only; another conversation's id → **404** | `200` — own | `200` — own | `200` — CROSS-STORE 3, any, audit-logged |
| 6.4 | `/chat/history/<int:conv_id>/` | `ChatMessage` | **CROSS-STORE 4** | `200` — own only, else **404** | `200` — own | `200` — own | `200` — CROSS-STORE 3, audit-logged |
| 6.5 | Chat answer content | — | — | **A chat page scoped to a shop stays scoped to that shop. Chat must not be a route by which a visitor learns about another store's products, prices or existence** | same | same | same |

### A4.3.7 Platform pages, store-neutral

No store data. All four actors get the same result.

| # | URL pattern | Owning model | Owning store | ANONYMOUS | CUSTOMER | VENDOR | SUPER ADMIN |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 7.1 | `/` | `SiteContent` | — | `200` | `200` | `200` | `200` |
| 7.2 | `/about/`, `/faq/`, `/privacy-policy/`, `/terms-conditions/`, `/shipping/`, `/returns/`, `/gallery/`, `/contact/` | `SiteContent` | — | `200` | `200` | `200` | `200` |
| 7.3 | `/newsletter/subscribe/` (POST) | `Newsletter` | — | `200` | `200` | `200` | `200` |
| 7.4 | `/delivery/**` | delivery config | — | `200` — pricing only | `200` | `200` | `200` |
| 7.5 | `/tools/pdf-to-word/` | — | — | `200` | `200` | `200` | `200` |

---

## A4.4 The rules this matrix encodes

### A4.4.1 The account area never renders inside a shop-scoped page

`/accounts/**` is CROSS-STORE 2 and legitimately spans shops. The constraint is
structural:

> **No template under `/accounts/**` may extend, include or inherit a
> shop-scoped template, and no shop-scoped template may be rendered from an
> `/accounts/**` view.**

Concretely, the account area must not render inside `<shop-branding>`. It shows
the **platform** chrome, and each order row links out to the shop it belongs to.
It must not inherit one shop's colours, logo, name or navigation, because doing
so would present one shop's other-shop orders as that shop's.

### A4.4.2 A vendor's own dashboard loads while their shop is suspended

| Condition | Storefront `/shops/<slug>/` | Vendor dashboard `/shops/<slug>/dashboard/` | Vendor's `StoreMembership` |
| --- | --- | --- | --- |
| Shop `active` | `200` | `200` | active |
| Shop `suspended` | **`404`** | **`200`** — banner + balance + orders + disputes | **still active** |
| Shop `verification_failed` | `404` | `200` — failure reason + resubmit form | active |
| Shop `draft` / `submitted` / `approved` / `payout_setup_pending` | `404` | `200` — application state screen | active |
| Shop withdrawn | `404` | `404` | revoked |

**The vendor is never locked out of their own money.** A suspended vendor can
still see their settlement balance, read their order history, and dispute a
deduction. Losing the storefront is the sanction; losing the ledger is not.

### A4.4.3 An anonymous visitor never sees another shop's data, on any surface

Enumerate them. This is a checklist, not a mood:

| Surface | Rule |
| --- | --- |
| Listings | `product.store_id == S` in the query |
| Category pages | `category.store_id == S` **and** `product.store_id == S` |
| Search | `product.store_id == S` in the query; **bare `/search/` returns nothing across stores** |
| Sitemap | active + opted-in shops only, at every depth |
| Breadcrumbs | `S`'s taxonomy only |
| "You may also like" | **`product.store_id == S`** |
| "Customers also viewed" | **`product.store_id == S`** |
| Quick view / JSON endpoints | **`product.store_id == S`**, else `404` |
| Cart contents | `cart.store` only |
| Open Graph / share previews | `S`'s data only |
| Pagination, faceted filters, sort orders | same `store_id == S` predicate |
| Error pages and 404 bodies | **must not** list suggestions from another store |
| `robots.txt`, feeds, `manifest` | no store data |

### A4.4.4 A vendor never sees another vendor's data, and never platform-wide spend

| Never visible to a vendor | Enforced at |
| --- | --- |
| Another vendor's products, categories, orders, customers, reviews, settlements | 4.2–4.18, all `store_id == S` |
| Another vendor's `StoreMembership` | 4.23 |
| A customer's **email address** | 4.14, 4.15 — delivery phone and address only |
| A customer's **platform-wide total spend** | 4.14, 4.15 — order count **in this shop only** |
| A customer's account history, wishlist, notifications, addresses, activity | 4.x never serves these |
| Whether a given person shops elsewhere at all | not derivable from any vendor surface |
| Another vendor's KYC, bank details or documents | 4.20, 4.21 |
| Whether another shop exists but is unlisted or suspended | **404 everywhere** |
| Platform-wide metrics, GMV, fee income, commission total | 5.8 is Super Admin only |
| Any other vendor's dashboard | 4.24 → `404` |

### A4.4.5 Super Admin access is exempt and audit-logged

- Super Admin sees **everything**: every shop including draft and suspended,
  every order, every payment, every metric.
- **Every** Super Admin access to a store-scoped or cross-store surface writes an
  audit entry with actor, timestamp, URL, store, object id and outcome.
- An unaudited Super Admin access is a **test failure**, not a warning.
- The exemption is **one-directional**: Super Admin is exempt from the
  cross-vendor rule. Nothing in the spec exempts a vendor.

---

## A4.5 Fixture requirements for the executable tests

The test module written from this matrix needs exactly this fixture set. Stated
here so the schema owner and the test writer agree before either starts.

| Fixture | Count | Properties |
| --- | --- | --- |
| Stores | 8 | one `draft`, one `submitted`, one `approved`, one `payout_setup_pending`, one `active`+listed, one `active`+**unlisted**, one `verification_failed`, one `suspended` |
| StoreMembership | 3 | vendor-a `owner` on active A; vendor-b `owner` on active B; a `revoked` membership on C |
| Users | 5 | anonymous (no row), customer, vendor-a, vendor-b, superuser |
| Dual-role user | 1 | a user who is a **customer** on active A and an **owner`** on active B — proves 4.25 |
| Products | 12 | 3 per active store, plus 1 on the unlisted store, 1 on the suspended store, 1 on the draft store |
| Categories | 8 | 2 per active store; two shops deliberately share a category **name** to prove the taxonomy is per-vendor |
| Carts | 4 | anonymous bound to A; customer bound to B; empty (no store); one seeded with a **mixed-store** item to prove 2.2 rejects it |
| Orders | 6 | 2 per active store; 1 in the suspended store; 1 on the unlisted store; 1 soft-deleted |
| PaymentTransactions | 6 | one per order |
| Settlements | 6 | one per order, including **one with a negative balance** |
| KYC document | 1 | on store A |

**The negative-balance settlement is mandatory.** A vendor-dashboard test suite
that never renders a negative balance has not tested the thing that matters
(E1 §5.4.3, A3.5.1, A3.7).

---

## A4.6 What this matrix does not specify

**Updated 2026-09-30**, now that the `stores` app has landed, so that the
matrix's assumptions can be checked against the real schema.

| # | Gap | Why | Status |
| --- | --- | --- | --- |
| Q1 | Exact URL prefix — `/shops/<slug>/dashboard/` vs `/vendor/<slug>/dashboard/` | A routing decision; the **scoping rules in every row are unaffected by it** | Open — routing owner |
| Q2 | Vendor dashboard URL when a user owns two shops | Assumed: the shop is always named in the URL. No "my dashboard" default | Open — routing owner |
| Q3 | Audit-log model for Super Admin accesses | `OrderAuditLog` exists for orders only; a cross-surface admin audit record is needed | Open — audit owner |
| Q4 | Does `/shops/` require authentication? | No — public. Opt-in is the only gate. `Store.is_listed_in_directory` default `False` | **Confirmed by schema** |
| Q5 | Rate-limit / pagination caps | Not scoping | Out of scope |
| Q6 | Should `robots.txt` disallow individual suspended shop slugs? | A 404 is sufficient; an explicit `Disallow` would confirm the slug existed | Specified: **do not** |
| Q7 | Does a suspended vendor still see their KYC document? | Yes, because they need it to fix whatever failed | Specified |
| Q8 | Does an order page render for a soft-deleted product? | Renders with the name retained, mirroring 3.8 | Products owner |

### A4.7 Gaps the matrix cannot close yet, and why

These are **not** scoping-rule gaps. They are gaps in the data the rules have to
run against, and each one makes a row above currently untestable.

| # | Gap | Rows it blocks | Consequence |
| --- | --- | --- | --- |
| G1 | **`Cart.store` does not exist.** | 2.1 – 2.7 | The whole "one vendor per checkout" guarantee is unenforceable. A customer can hold items from two shops in one cart today, and `order.store` has no cart binding to be derived from. **The single most important gap.** |
| G2 | **No `Settlement` model.** | 4.16, 4.17, and A3.5/A3.7 | A settlement balance that can go negative needs a row to sit on. The negative-balance fixture in A4.5 cannot be built. |
| G3 | **No activation audit/event table.** | 5.13, A2.8 Q6 | "Who suspended this shop and why" is unanswerable after the fact, so the audit-log assertions have nowhere to land. |
| G4 | **No vendor URL routes exist yet.** | all of 4.x | The vendor dashboard has not been routed. The scoping rules are specified and testable-once-routed; they are not testable today. |
| G5 | **`OrderAuditLog` is order-scoped only.** | 5.2 – 5.13 | Super Admin cross-store audit needs a surface-agnostic record, not an `OrderAuditLog` row. |

**G1 and G2 are blocking for the sections that follow.** Everything in A4 that
concerns the public storefront (1.x), the customer account area (3.x) and Super
Admin's read access (5.x) is testable against the schema as it stands.