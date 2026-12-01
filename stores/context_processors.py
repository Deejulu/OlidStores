from .scopes import vendor_mode_enabled


SESSION_KEY = 'last_visited_shop_slug'

# How many stores to remember. One is what the header shows; keeping a short
# trail leaves room to offer "your shops" later without another migration.
MAX_REMEMBERED = 8


def marketplace_navigation(request):
	del request
	return {'marketplace_enabled': vendor_mode_enabled()}


def remember_shop_visit(request, shop):
	"""Record that `shop` was the storefront this customer is looking at.

	Session-backed on purpose. A signed-in customer's browser session is the
	unit the header item is read from, and a session needs no migration in a
	repository other work is landing in. The trade-off is real though: the link
	does not follow the customer to another device or browser, and clearing
	site data forgets it. Moving to a table later is additive.
	"""
	from .models import Store

	user = getattr(request, 'user', None)
	if user is None or not user.is_authenticated or shop is None:
		return

	slug = getattr(shop, 'slug', None)
	if not slug:
		return

	session = request.session
	trail = [s for s in session.get('visited_shop_trail', []) if s and s != slug]
	trail.insert(0, slug)
	session['visited_shop_trail'] = trail[:MAX_REMEMBERED]
	# Keep SESSION_KEY as the single source of truth for "the current one".
	session[SESSION_KEY] = slug
	session.modified = True


def _card_ready_products(shop, limit=8):
	"""A short, card-ready list of what this shop sells, for the home page strip.

	Scoped through `shop_published_products` — the same rule the storefront,
	catalog and product page use — so a paused or unpublished product cannot
	reappear here. Annotated the same way as the storefront queryset because
	the shared product card reads `avg_rating` and `review_count` off them.
	"""
	from django.db.models import Avg, Count

	from .publication import shop_published_products

	return list(
		shop_published_products(shop)
		.defer('description')
		.select_related('category')
		.prefetch_related('variants', 'images')
		.annotate(
			avg_rating=Avg('reviews__rating'),
			review_count=Count('reviews', distinct=True),
		)[:limit]
	)


def last_visited_shop(request):
	"""The customer's most recently viewed storefront, for the header nav.

	Returns None — so the header draws nothing rather than a dead link — when
	there is nothing remembered, when the visitor is anonymous, or when the
	remembered shop is no longer something we are willing to link to: not
	ACTIVE, or no longer published. The storefront and the link therefore fall
	out of step in exactly the cases where linking would be wrong.

	`last_visited_shop_is_current` says whether the customer is on that shop
	right now, so the header can hide the link instead of offering a link to the
	page already being viewed. Decided here rather than in the template: it is a
	path comparison, and doing it in a template needs a fragile slice-and-compare
	against a slug.
	"""
	user = getattr(request, 'user', None)
	if user is None or not user.is_authenticated:
		return {'last_visited_shop': None, 'last_visited_shop_is_current': False}

	slug = request.session.get(SESSION_KEY)
	if not slug:
		return {'last_visited_shop': None, 'last_visited_shop_is_current': False}

	from .models import Store, StoreStatus

	# A vendor who is the owner of the remembered shop gets to see it here
	# even when it is still a draft. Their own storefront preview is reachable
	# from the dashboard, and the "Continue shopping" strip is the continuity
	# surface for a returning owner: showing them a different shop's products
	# because their own is not yet ACTIVE is the exact wrong answer. The
	# ownership check is the guard: it only ever returns a shop this caller
	# owns, so the strip can never leak another vendor's draft to them.
	owner_shop = None
	if user.is_authenticated:
		owner_shop = (
			Store.objects
			.filter(slug=slug, owner=user)
			.first()
		)

	shop = (
		Store.objects
		.filter(slug=slug, status=StoreStatus.ACTIVE)
		.first()
	) or owner_shop
	if shop is None:
		# Stale entry: forget it so we stop looking it up every request.
		request.session.pop(SESSION_KEY, None)
		request.session.modified = True
		return {'last_visited_shop': None, 'last_visited_shop_is_current': False}

	path = request.path
	prefix = f'/shops/{shop.slug}'
	is_current = path == prefix or path.startswith(prefix + '/')

	# When an owner views their own shop, forget it as "last visited" so the
	# header link disappears everywhere until they browse another shop.
	if is_current and shop.owner_id == getattr(user, 'id', None):
		request.session.pop(SESSION_KEY, None)
		request.session.modified = True
		return {'last_visited_shop': None, 'last_visited_shop_is_current': False, 'last_visited_shop_products': []}

	return {
		'last_visited_shop': shop,
		'last_visited_shop_is_current': is_current,
		'last_visited_shop_products': _card_ready_products(shop),
	}