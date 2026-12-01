"""Resolving the shop a request is about.

There is exactly one place that decides whether a shop slug may be served to
the public, so that "unknown shop" and "shop not currently available" cannot
drift apart between views.
"""

from django.http import Http404

from .models import Store, StoreStatus
from .scopes import vendor_mode_enabled
from .utils import DEFAULT_STORE_SLUG


class ShopUnavailable(Exception):
	"""The shop exists but is not publicly servable.

	Raised instead of Http404 so a view can render "this shop is not currently
	available" while still returning a 404 status. A suspended shop must not
	confirm to the public that it exists as a shop, but a customer who clicked
	through from the platform catalog deserves a better page than a bare 404.
	"""

	def __init__(self, store):
		super().__init__(f'Shop {store.slug} is not currently available')
		self.store = store


# Statuses that may never be served publicly, whatever the request.
PRIVATE_STATUSES = frozenset({
	StoreStatus.DRAFT,
	StoreStatus.SUBMITTED,
	StoreStatus.APPROVED,
	StoreStatus.PAYOUT_SETUP_PENDING,
	StoreStatus.VERIFICATION_FAILED,
	StoreStatus.SUSPENDED,
})


def is_publicly_servable(store):
	return store is not None and store.status == StoreStatus.ACTIVE


def resolve_shop(slug):
	"""Return the active shop for `slug`.

	With VENDOR_MODE off, only the platform's own shop is served: the tenant
	layer ships dark, so a newly onboarded shop must be unreachable by a
	customer even if it is marked active. The platform's own storefront keeps
	working, because that is the site that existed before the store foreign
	keys did.

	Raises Http404 when no shop has that slug, and ShopUnavailable when the
	shop exists but is not servable. Callers that want the distinction render
	ShopUnavailable as a friendly 404 and let Http404 fall through to the
	standard handler.
	"""
	store = Store.objects.filter(slug=slug).first()
	if store is None:
		raise Http404('No shop with that address.')

	if not vendor_mode_enabled() and store.slug != DEFAULT_STORE_SLUG:
		# Dark: do not even confirm the shop is configured.
		raise Http404('No shop with that address.')

	if not is_publicly_servable(store):
		raise ShopUnavailable(store)
	return store
