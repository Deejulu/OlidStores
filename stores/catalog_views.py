"""The platform catalog at /catalog/.

The second deliberately cross-store surface, and the one that most needs the
opt-in honoured: browsing here is cross-shop by design, so the set of products
that may appear is the whole security question. A product appears only when its
shop is ACTIVE, the shop opted in, and the product itself has not been opted out
individually. A product the operator has paused is not offered here either, even
though its shop is active and opted in: this page advertises, and a paused
product is not for sale.

Buying still happens inside one shop. Every product links into its own shop's
shop-branded page at its own URL, and adding to cart from there binds the cart to
that shop. This page never renders a recommendation or "customers also viewed"
strip, because such a widget on a cross-store listing is cross-store by
proximity and would be the easiest way to leak one shop's catalogue into
another's page.
"""

from django.core.paginator import EmptyPage, PageNotAnInteger, Paginator
from django.db.models import Q
from django.http import Http404
from django.shortcuts import render

from .publication import catalog_published_products
from .scopes import vendor_mode_enabled

PER_PAGE = 24


def _catalog_queryset():
	"""Every product eligible to appear in the platform catalog.

	The eligibility rule itself lives in stores/publication.py, because the
	cross-store opt-in is also what a paused product has to clear: a product the
	operator has paused is not offered anywhere, including here, even though the
	shop is active and opted in. This only adds the shaping - the joins the
	template needs and the order the page is presented in.
	"""
	return (
		catalog_published_products()
		.select_related('store', 'category')
		.order_by('-created_at')
	)


def catalog(request):
	"""Every listed product from every opted-in shop."""
	if not vendor_mode_enabled():
		raise Http404('Vendor features are not enabled.')

	query = (request.GET.get('q') or '').strip()

	products = _catalog_queryset()
	if query:
		products = products.filter(
			Q(name__icontains=query) | Q(description__icontains=query)
		)

	page_number = request.GET.get('page') or 1
	paginator = Paginator(products, PER_PAGE)
	try:
		page = paginator.page(page_number)
	except PageNotAnInteger:
		page = paginator.page(1)
	except EmptyPage:
		page = paginator.page(paginator.num_pages)

	return render(request, 'stores/catalog.html', {
		'products': page.object_list,
		'page_obj': page,
		'paginator': paginator,
		'query': query,
		'total_products': paginator.count,
		})