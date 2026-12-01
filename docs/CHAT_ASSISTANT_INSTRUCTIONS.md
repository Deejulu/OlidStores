# Marketplace Chat Assistant: Scope and Operating Instructions

This guide records the intended behavior, current implementation, safety rules,
and verification steps for the site chat assistant. It is for anyone continuing
the chat work or diagnosing a report that the header chat icon does not respond.

## 0. Copy/paste handoff prompt for another AI

You are continuing work on the Olid Stores marketplace chat assistant in this
repository. Read this guide first, then inspect the current code and worktree
before changing anything. The user wants the chat to work as a marketplace-wide
shopping and support assistant, not just a canned FAQ bot. They expect it to
answer public vendor-count questions, explain how to shop and use the site,
direct people to real sections such as order history, payments, and receipts,
and answer supported questions about the signed-in customer's own orders and
payments. Do not invent information or expose another customer's data.

The user's original symptom was that tapping the chat/message icon in the site
header did nothing. Previous investigation found the widget in `templates/base.html`
and `static/css/chat-widget.css`; an earlier CSRF failure on chat POST requests
was addressed by including the widget CSRF token. The mobile panel was also
constrained to viewport height, and the stylesheet URL uses a version query to
avoid stale browser caching. A fresh local browser test after restarting the
server confirmed a real pointer click opened the panel at mobile width, but the
user's reported problem was not conclusively reproduced on their own browser or
device. Do not tell the user the issue is fixed based only on an HTTP 200 page
response. Reproduce the tap in the relevant browser/device state, check whether
an overlay intercepts it, verify the panel opens, and then test the full
start/send/poll/reply flow.

The intended shop-chat fallback gives the vendor 20 seconds to reply. If typing
was recorded, the window may extend to 60 seconds from the customer's message.
The current fallback check happens during customer polling, not in an independent
background task. Preserve shop-scoped context and strict conversation/customer
ownership. FAQ matching still exists as a secondary fallback; it has not been
removed.

Relevant implementation and regression files are listed in section 4 below.
Focused tests previously passed (30 chat tests); Django emitted an existing
Axes warning about `AXES_LOCKOUT_PARAMETERS` not including `ip_address`. For
local browser work, use the SQLite sandbox command in section 6, not production
settings. The default settings previously failed migration validation because
they omitted local `stores` and `delivery` app registration needed by existing
migrations. A local server was running on port 8000 at the time this handoff was
written, but verify it before relying on it.

The worktree contains many unrelated untracked files and existing local changes.
Do not reset, clean, delete, or overwrite them. Make only narrow changes needed
for the reproduced issue, add a regression test, run the focused tests, and
verify the browser behavior. Do not claim success until the exact customer
symptom has been retested.

## 1. Product goal

Treat chat as a marketplace-aware shopping and support assistant, not merely a
keyword-matched FAQ widget. It should help customers understand the marketplace,
find site features, and get grounded answers about their own account. It must
not claim that it can answer every possible question: when the available site or
account data cannot verify an answer, it should say so and offer a useful next
step.

The header chat icon opens the support chat panel. It is an entry point, not an
online/offline indicator. A customer can start a conversation whether or not a
vendor is currently available.

## 2. Expected customer-facing behavior

### Marketplace and site guidance

- Explain the basic shopping flow and where to browse shops and cross-shop
  products.
- Answer the count of publicly listed vendors using the same visibility rules
  as the public shop directory. Do not count draft, inactive, or unlisted shops.
- Give verified destinations for common tasks:
  - Shop directory: `/stores/shops/`
  - Cross-shop catalog: `/stores/catalog/`
  - Cart and checkout: `/cart/`
  - Signed-in order history: `/accounts/orders/`
  - Payments and available receipts: `/cart/history/`
  - Profile: `/accounts/profile/`
  - Wishlist: `/accounts/wishlist/`
  - Platform contact: `/contact/`
- If a requested button or page is not covered by the verified route map, ask
  what page the customer is on or direct them to support. Do not invent a URL.

### Customer-specific questions

- For an authenticated customer, answer supported questions about that
  customer's own orders and payments, including the latest order/vendor when
  data is available.
- Search the customer's order history across the marketplace, even if the chat
  was opened from one shop.
- Filter account queries explicitly to the authenticated customer and exclude
  deleted orders. Never expose another customer's orders, payment records,
  addresses, or identifiers.
- For a guest asking for account-specific information, request that they sign in
  and retry. Do not infer identity from a name or email typed into the chat.
- Only report order status, payment status, tracking, item, price, stock, and
  receipt details present in trusted application data. Do not fabricate them.

### FAQ and AI behavior

- Deterministic marketplace and account handlers should answer known questions
  before broad FAQ matching or AI fallback.
- FAQ rules still exist. Their keyword matching was tightened to reduce
  unrelated answers; they have not been removed. Treat them as a secondary
  mechanism, not the complete product design.
- AI replies must use current shop context for shop-specific questions and must
  follow the verified site map. Never mix one shop's policy into another shop's
  answer.
- When the bot cannot verify an answer, it should say so and provide a clear
  handoff or next step rather than returning a plausible-sounding guess.

## 3. Vendor-first response timing

For a conversation attached to a shop:

1. After a customer message, give the shop 20 seconds to reply.
2. If the shop has started typing during that customer's response window, allow
   the shop up to 60 seconds total from the customer message.
3. If no human shop reply arrives by the applicable deadline, attempt the
   shop-aware assistant response.
4. A human reply takes precedence. Do not send a bot fallback after a human has
   replied, and do not send the same fallback twice for one customer message.
5. Keep the bot's policy and product context scoped to the shop attached to the
   conversation.

Important implementation caveat: fallback timing is checked when the customer
polls the conversation endpoint. It is not currently an independent scheduled
background job. The widget must continue polling for the 20/60-second fallback
to be evaluated. If the product later requires a reply while the customer has
closed the page, implement a real background task and test its retry/idempotency
behavior rather than relying on browser polling.

## 4. Implementation map

- `templates/base.html`
  - Header launcher button (`#fcFab`), support panel, CSRF token, open/close
    handlers, widget startup, message submission, and polling.
- `static/css/chat-widget.css`
  - Panel, teaser, unread indicator, responsive layout, and mobile height rules.
- `core/urls.py`
  - Routes for chat start, send, poll, and vendor typing signals.
- `core/views.py`
  - Conversation ownership, auto-reply routing, marketplace/navigation answers,
    customer account lookups, shop fallback timing, and poll responses.
- `core/ai_reply.py`
  - AI prompt, shop-scoped context, grounding constraints, and verified site
    destinations.
- `core/models.py` and `core/migrations/0034_chatconversation_store.py`,
  `core/migrations/0035_chatconversation_vendor_typing.py`
  - Store association and vendor typing timestamps for chat conversations.
- `core/test_chat_marketplace_assistant.py`
  - Marketplace answers, route guidance, customer order lookup, guest behavior,
    and false FAQ-trigger regressions.
- `core/test_chat_vendor_fallback.py`
  - CSRF, shop-aware prompt, vendor response timing, typing, and fallback
    regressions.
- `core/test_chat_ownership.py`
  - Conversation ownership and guest-session access controls.

Keep these surfaces consistent when changing the widget or reply pipeline. A
working button alone does not prove that a chat can be created, polled, and
answered.

## 5. Header icon and widget diagnostic procedure

When a customer reports that tapping the header icon does nothing:

1. Confirm the development server is actually listening and the page returns
   HTTP 200. A disconnected browser page can remain visible while localhost is
   unavailable.
2. Open a fresh page or hard-refresh the current page to avoid stale HTML,
   JavaScript, or stylesheet assets.
3. In the browser inspector, verify that `#fcFab` exists, is visible, enabled,
   and has non-zero dimensions. Confirm `#fcPanel` exists and the widget script
   has attached the click handler.
4. Tap the icon with a real pointer click at both desktop and mobile viewport
   sizes. Verify that `.fc-panel` gains the `open` class and becomes visible.
5. Check whether a visible teaser, navigation drawer, or other overlay intercepts
   the tap. The header launcher must remain operable when the teaser appears.
6. Confirm the open panel can accept a message and submit `POST /chat/start/`.
   Check the response and browser network/console errors; an HTTP 403 usually
   indicates a missing or stale CSRF token.
7. Confirm `GET /chat/poll/<conversation-id>/` returns successfully and that
   messages appear. Exercise a short greeting and a marketplace/navigation
   question separately.
8. Test at a narrow mobile viewport. The panel must fit the viewport, remain
   scrollable, and not place the send controls off-screen.
9. If the button click handler works but chat requests fail, diagnose the server,
   CSRF/session, and endpoint behavior separately from the launcher.

The prior disconnected page produced `ERR_CONNECTION_REFUSED`; after restarting
the local server, a fresh browser page returned HTTP 200 and a real pointer click
opened the panel at mobile width. Do not claim a code fix for a click issue
unless it is reproduced and retested in the customer's relevant viewport.

## 6. Local development server

Use the local SQLite sandbox for browser work. In PowerShell, from the project
root, start:

```powershell
& '.\.venv\Scripts\python.exe' manage.py runserver 0.0.0.0:8000 --settings=e_stores.settings_local_sqlite --noreload
```

Then verify the process is listening on port 8000 and request
`http://127.0.0.1:8000/`. Keep the server process alive while reproducing browser
issues. The local sandbox settings keep browser testing on the local SQLite
database and local file storage.

In this checkout, running with the default settings previously failed during
migration graph validation because those settings did not register the local
`stores` and `delivery` apps required by existing migrations. Use the explicit
local SQLite settings above for local browser testing; do not try to repair or
fake migrations just to get a local server started.

## 7. Regression checks

Run the focused chat tests using the project virtual environment and local
settings:

```powershell
& '.\.venv\Scripts\python.exe' manage.py test `
  core.test_chat_marketplace_assistant `
  core.test_chat_vendor_fallback `
  core.test_chat_ownership `
  core.tests.ChatAccountIntentTests `
  core.tests.ChatTier1MatchTests `
  --settings=e_stores.settings_local_sqlite --verbosity 0
```

The expected checks include:

- Vendor counts honor public-directory visibility.
- Navigation answers use real destinations.
- The latest order/vendor is taken from the signed-in customer's cross-shop
  history and never another customer's data.
- Guests receive a sign-in prompt for account-specific questions.
- Generic wording does not trigger an unrelated canned reply.
- CSRF-protected widget requests succeed.
- The shop gets 20 seconds normally and up to 60 seconds if typing was recorded.
- Human replies suppress fallback and bot replies do not repeat.
- Other users and sessions cannot read or send into a customer's conversation.

After backend tests, still test the rendered header launcher and a complete
browser conversation; unit tests do not validate the user's tap target, browser
cache, overlays, or local server availability.

## 8. Remaining product and engineering work

- Decide whether to retire FAQ rules or keep them strictly as a secondary
  fallback. Do not silently remove existing coverage before that decision.
- Expand the verified site map only after checking that each destination exists
  and is available to the audience being guided.
- Add grounded handlers for additional customer questions only when the data
  source, privacy scope, expected answer, and failure behavior are clear.
- Consider background-triggered vendor fallback only if the desired behavior
  must work after the customer leaves the page.
- Continue investigating any reported icon failure on the exact page, device
  width, browser state, and server instance where it occurs.

## 9. Completion checklist for future changes

- [ ] Reproduce the reported behavior before editing.
- [ ] Identify whether the failure is in the launcher, widget UI, network
      request, server, reply classification, or data lookup.
- [ ] Keep customer data scoped to the authenticated customer.
- [ ] Keep shop policies and fallback context scoped to the associated shop.
- [ ] Add focused regression coverage for the exact behavior changed.
- [ ] Run focused tests and inspect failures rather than treating a page HTTP 200
      as proof the chat works.
- [ ] Verify open, close, send, poll, and answer flows in a fresh browser page at
      desktop and mobile sizes.
- [ ] Leave the local development server running when it is needed for the
      requested browser verification.
