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
from django.db.models import Q, Count
from django.http import Http404
from django.shortcuts import render

from products.models import Category
from .publication import catalog_published_products
from .scopes import vendor_mode_enabled

PER_PAGE = 24


def _catalog_queryset():
	"""Every product eligible to appear in the platform catalog."""
	return (
		catalog_published_products()
		.select_related('store', 'category')
		.order_by('-created_at')
	)


def _category_cards(query='', sort='name'):
	"""Distinct (store, category) groups among published products.

	Each group becomes one card on the catalog landing page, mirroring the
	"Explore Collections" section on the home page. The card carries the
	vendor's name, the category name and the product count for that group.
	"""
	qs = (
		catalog_published_products()
		.values('store__id', 'store__name', 'store__slug',
				'category__id', 'category__name', 'category__slug')
		.annotate(product_count=Count('id'))
	)
	if query:
		qs = qs.filter(
			Q(category__name__icontains=query) | Q(store__name__icontains=query)
		)
	if sort == 'name_desc':
		qs = qs.order_by('-category__name', 'store__name')
	elif sort == 'count_desc':
		qs = qs.order_by('-product_count', 'category__name', 'store__name')
	elif sort == 'vendor':
		qs = qs.order_by('store__name', 'category__name')
	else:
		qs = qs.order_by('category__name', 'store__name')
	return list(qs)


def catalog(request):
	"""The marketplace catalog, grouped by category.

	Landing view (no ``category`` param): a grid of category cards, one per
	(store, category) group, each linking to the products under it. Selecting
	a card (or passing ``?category=<pk>``) renders the products in that
	category. Search (``q``) filters both surfaces.
	"""
	if not vendor_mode_enabled():
		raise Http404('Vendor features are not enabled.')

	query = (request.GET.get('q') or '').strip()
	category_param = (request.GET.get('category') or '').strip()
	sort = (request.GET.get('sort') or 'name').strip()

	products = _catalog_queryset()
	if query:
		products = products.filter(
			Q(name__icontains=query) | Q(description__icontains=query)
		)

	selected_category = None
	if category_param.isdigit():
		selected_category = Category.objects.filter(pk=int(category_param)).select_related('store').first()
		if selected_category is not None:
			products = products.filter(category__pk=selected_category.pk)

	page_number = request.GET.get('page') or 1
	paginator = Paginator(products, PER_PAGE)
	try:
		page = paginator.page(page_number)
	except PageNotAnInteger:
		page = paginator.page(1)
	except EmptyPage:
		page = paginator.page(paginator.num_pages)

	category_cards = _category_cards(query, sort)

	return render(request, 'stores/catalog.html', {
		'products': page.object_list,
		'page_obj': page,
		'paginator': paginator,
		'query': query,
		'total_products': paginator.count,
		'category_cards': category_cards,
		'selected_category': selected_category,
		'category_param': category_param,
		'sort': sort,
	})