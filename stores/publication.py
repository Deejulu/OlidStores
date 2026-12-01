"""Which products the platform is allowed to publish, in one place.

There are two publication rules and the difference between them is the whole
point of keeping them apart:

``catalog_published_products`` is the CROSS-SHOP rule. Browsing the platform
catalog at /catalog/ is cross-store by design, so a product may appear only when
its shop is ACTIVE, the shop opted in, and the product itself has not been opted
out individually.

``shop_published_products`` is the SINGLE-SHOP rule. A shop's own storefront
shows that shop's products and nothing from anywhere else. The per-product
catalog opt-out is deliberately NOT applied here: that flag means "do not
advertise this item to other shops", and a vendor who hides one product from
the catalog must still be able to sell it in their own shop.

Both rules drop the same two classes of product, because neither belongs on a
page a customer can buy from:

  * ``is_sample`` - rows written by the sample data tool, not real stock. The
    sample tool can target any store, so leaving these in is how demo rows end
    up published as if they were somebody's catalogue.
  * ``is_editable=False`` - the admin's "Paused". Checkout refuses these inside
    the order service (orders/services.py), so no path sells one, but nothing
    stops a listing from advertising it until somebody tries to buy it. This is
    the display half of that rule.

The shop ACTIVE gate is deliberately absent from the single-shop rule. The
platform's own shop predates the activation state machine and applying the gate
to it would take the live storefront offline, which is the same exemption
orders/services.py makes and for the same reason. Vendor shops are gated one
level up instead, by stores/resolvers.py, which serves a 404 for anything that
is not ACTIVE - so no suspended shop is reachable through its own storefront.

Callers add their own select_related/order_by on top; these two functions
decide eligibility only, so the rule cannot be half-applied by forgetting a
clause at a call site.
"""

from django.conf import settings

from products.models import Product

from .models import StoreStatus


def sample_data_visible():
	"""Whether demo rows may appear on public pages.

	Sample products are excluded from the storefront by design: they are written
	by the sample data tool, not real stock, and the tool can target any store,
	so leaving them in is how demo rows end up published as somebody's catalogue.

	That rule makes the marketplace look empty in development - 182 of 193
	products here are sample rows - and an empty catalog is impossible to judge
	by eye. So the rule is made switchable rather than weakened: set
	SHOW_SAMPLE_DATA=True locally to publish demo rows, and it stays OFF
	everywhere else, defaulting to OFF so a deployment can never leak demo stock
	by forgetting a setting.

	Read through django.conf.settings on every call so override_settings in a
	test takes effect immediately.
	"""
	return bool(getattr(settings, 'SHOW_SAMPLE_DATA', False))


def catalog_published_products():
	"""Every product the cross-shop platform catalog may publish.

	The per-product ``is_listed_in_catalog`` is a nullable override: NULL means
	inherit the shop's setting, False hides this one product. Filtering on
	``False`` rather than on truthiness is what makes the override work.
	"""
	published = Product.objects.filter(
		store__status=StoreStatus.ACTIVE,
		store__is_listed_in_catalog=True,
		is_editable=True,
	).exclude(is_listed_in_catalog=False)
	if not sample_data_visible():
		published = published.filter(is_sample=False)
	return published


def shop_published_products(store):
	"""Every product one shop's own storefront may publish.

	``store`` is required and must already be resolved. It is not optional
	because a missing store and "every store" are the same queryset here, and
	reading an unscoped listing as a shop page is exactly the leak this module
	exists to prevent.
	"""
	if store is None:
		raise ValueError(
			"shop_published_products(None) would publish every shop's catalogue. "
			"Resolve the shop first."
		)
	published = Product.objects.filter(store=store, is_editable=True)
	if not sample_data_visible():
		published = published.filter(is_sample=False)
	return published
