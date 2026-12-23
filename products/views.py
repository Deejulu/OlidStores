from django.views.generic import ListView, DetailView
from .models import Product, Category
from django.shortcuts import get_object_or_404, render
from django.http import JsonResponse, Http404, HttpResponseRedirect
from django.urls import reverse
from django.db.models import Q, Count, Prefetch, Avg
from django.core.cache import cache
from django.template.loader import render_to_string
from django.views.decorators.http import require_GET
from django.core.paginator import Page
import re


def _platform_store():
	"""The one shop this legacy surface is allowed to publish.

	`/shop/`, `/shop/<slug>/` and `/search/` are the platform's own storefront,
	written when there was exactly one shop and nothing to scope to. They are not
	a cross-store listing, so the rule that applies is the single-shop one,
	pinned to the default store. The other views in this module already resolve
	the shop this way; the listings did not, which is how a shop that had opted
	out of both the directory and the catalog could still be published in the
	platform's own shop.
	"""
	from stores.utils import get_default_store
	return get_default_store()


def _platform_published_products():
	"""Products the legacy storefront may show, scoped to the platform's shop.

	Sample rows and paused products are excluded by the shared rule, exactly as
	on the catalog and the vendor shop pages.
	"""
	return _shop_published_products(_platform_store())


def _shop_published_products(store):
	"""The published products of one resolved shop.

	Imported inside the call rather than at module scope: products/views.py is
	loaded while the URLconf is built, and the tenant app is not necessarily
	imported yet at that point.
	"""
	from stores.publication import shop_published_products
	return shop_published_products(store)


def _platform_categories():
	"""The platform shop's own taxonomy.

	The category sidebar and the search filter list used to enumerate every
	shop's categories, which published another shop's taxonomy - the names
	themselves - inside the platform's own pages.
	"""
	return Category.objects.filter(store=_platform_store())


def _search_terms(raw_query):
	"""Split a raw query into non-empty whitespace-separated terms."""
	return [t for t in re.split(r'\s+', (raw_query or '').strip()) if t]


def _term_q(term):
	"""Match a single term against every searchable product field."""
	return (
		Q(name__icontains=term) |
		Q(description__icontains=term) |
		Q(category__name__icontains=term)
	)


def filter_products_by_search(queryset, raw_query):
	"""
	Apply free-text product search to `queryset`.

	A plain `name__icontains=query` treats the whole query as ONE literal
	substring, so "Blue Dress" finds nothing when no single product contains
	those words back-to-back, and "Running Blue" fails even though the
	product is called "Blue Running Sneakers". That made search feel random:
	the same product appeared or vanished depending on word order.

	Every term must now match (AND), in any order and in any searched field.
	If that returns nothing, fall back to matching ANY term so the shopper
	gets related products rather than a dead end.
	"""
	terms = _search_terms(raw_query)
	if not terms:
		return queryset

	all_terms = Q()
	for term in terms:
		all_terms &= _term_q(term)

	filtered = queryset.filter(all_terms)
	if filtered.exists():
		return filtered

	any_term = Q()
	for term in terms:
		any_term |= _term_q(term)
	return queryset.filter(any_term)


class ShopListView(ListView):
	model = Product
	template_name = 'products/shop.html'
	context_object_name = 'products'
	paginate_by = 24

	def dispatch(self, request, *args, **kwargs):
		response = super().dispatch(request, *args, **kwargs)
		response['Cache-Control'] = 'no-store, no-cache, must-revalidate, private'
		response['Pragma'] = 'no-cache'
		response['Expires'] = '0'
		return response

	def get_queryset(self):
		# Scoped to the platform's own shop, like every other view on this
		# legacy surface. Unscoped, this listing published every vendor's
		# catalogue on the platform's own shop page.
		queryset = _platform_published_products().defer('description').select_related('category').prefetch_related('variants', 'images').annotate(
			avg_rating=Avg('reviews__rating'),
			review_count=Count('reviews', distinct=True)
		)
		category_slug = self.request.GET.get('category')
		stock = self.request.GET.get('stock')
		sort = self.request.GET.get('sort')
		search = self.request.GET.get('search')
		min_price = self.request.GET.get('min_price')
		max_price = self.request.GET.get('max_price')
		min_rating = self.request.GET.get('min_rating')

		if search:
			queryset = filter_products_by_search(queryset, search)

		if category_slug:
			# Scoped to the platform's own store, like the rest of this legacy
			# surface. Category slugs are now unique per shop, so an unscoped
			# lookup raises MultipleObjectsReturned as soon as two shops share
			# a category name.
			try:
				category = Category.objects.get(
					store=_platform_store(), slug=category_slug,
				)
				queryset = queryset.filter(category=category)
			except Category.DoesNotExist:
				queryset = queryset.none()
		if stock in ('in', 'in_stock'):
			queryset = queryset.filter(stock__gt=0)
		elif stock in ('out', 'out_of_stock'):
			queryset = queryset.filter(stock__lte=0)

		# Price range filter
		if min_price:
			try:
				queryset = queryset.filter(price__gte=float(min_price))
			except (ValueError, TypeError):
				pass
		if max_price:
			try:
				queryset = queryset.filter(price__lte=float(max_price))
			except (ValueError, TypeError):
				pass

		# Rating filter
		if min_rating:
			try:
				queryset = queryset.filter(avg_rating__gte=float(min_rating))
			except (ValueError, TypeError):
				pass

		if sort in ('asc', 'price_asc'):
			queryset = queryset.order_by('price')
		elif sort in ('desc', 'price_desc'):
			queryset = queryset.order_by('-price')
		elif sort == 'newest':
			queryset = queryset.order_by('-created_at')
		elif sort == 'popular':
			queryset = queryset.annotate(order_count=Count('orderitem')).order_by('-order_count', '-created_at')
		elif sort == 'rating':
			queryset = queryset.order_by('-avg_rating', '-review_count')
		else:
			queryset = queryset.order_by('-created_at')
		return queryset

	def get_context_data(self, **kwargs):
		context = super().get_context_data(**kwargs)
		# Ensure the template receives a paginated page object for products
		page_obj = context.get('page_obj')
		if page_obj is not None and isinstance(page_obj, Page):
			context['products'] = page_obj
		context['categories'] = list(
			_platform_categories()
			.annotate(product_count=Count('products'))
			.all()[:11]
		)
		# Suggested products (used when no results) — cached for 10 minutes.
		# The key stays global because the queryset behind it is pinned to the
		# platform's own shop: a per-shop key would imply the list could ever
		# contain a vendor's products, which is the thing being prevented.
		suggested = cache.get('shop_suggested_products')
		if suggested is None:
			suggested = list(_platform_published_products().select_related('category').prefetch_related('variants', 'images').order_by('-created_at')[:6])
			cache.set('shop_suggested_products', suggested, 600)
		context['suggested_products'] = suggested
		context['page_title'] = "Shop All Products - Olid Stores"
		context['search_query'] = self.request.GET.get('search', '')

		# Top products for the shop-page image slider. Reuses the cached
		# suggested-products list (same scope, same 10-minute TTL) so the slider
		# and the empty-state grid never disagree about what is available.
		context['top_products'] = suggested

		# Add filter values to context for form persistence
		context['min_price'] = self.request.GET.get('min_price', '')
		context['max_price'] = self.request.GET.get('max_price', '')
		context['min_rating'] = self.request.GET.get('min_rating', '')

		# Add total product count — always use the paginator count (already computed)
		if hasattr(context.get('products'), 'paginator'):
			context['total_products'] = context['products'].paginator.count
		else:
			context['total_products'] = 0
		
		# Add wishlist product IDs and wishlist object for the current user
		if self.request.user.is_authenticated:
			try:
				from users.models import Wishlist
				wishlist = Wishlist.objects.filter(user=self.request.user).prefetch_related('products').first()
				if wishlist:
					context['wishlist_product_ids'] = list(wishlist.products.values_list('id', flat=True))
					context['user_wishlist'] = list(wishlist.products.all())
				else:
					context['wishlist_product_ids'] = []
					context['user_wishlist'] = []
			except:
				context['wishlist_product_ids'] = []
				context['user_wishlist'] = []
		else:
			context['wishlist_product_ids'] = []
			context['user_wishlist'] = []

		# Ensure each product has a display_stock attribute which accounts for variants
		products_page = context.get('products')
		if products_page is not None:
			# `products_page` may be a paginator Page or a QuerySet/list
			if hasattr(products_page, 'object_list'):
				iterable = products_page.object_list
			else:
				iterable = products_page
			for p in iterable:
				try:
					variant_stock = sum(v.stock for v in p.variants.all()) if hasattr(p, 'variants') else 0
					p.display_stock = (p.stock or 0) + (variant_stock or 0)
				except Exception:
					p.display_stock = p.stock or 0
		
		return context

	def render_to_response(self, context, **response_kwargs):
		# If AJAX request, return only the product cards partial
		request = self.request
		if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.GET.get('ajax'):
			from django.shortcuts import render
			# Support layout param from query
			layout = request.GET.get('layout', '')
			context['layout_class'] = 'list-layout' if layout == 'list' else ''
			return render(request, 'products/_product_grid_partial.html', context)
		return super().render_to_response(context, **response_kwargs)

class ProductDetailView(DetailView):
	"""Legacy single-store product page at /shop/<slug>/.

	Scoped to the platform's own store and redirected to that shop's canonical
	URL. Left unscoped it would be worse than merely stale: product slugs are now
	unique per shop, so two shops may both have a "blue-shirt" and an unscoped
	lookup by slug raises MultipleObjectsReturned the moment they do.
	"""
	model = Product
	template_name = 'products/product_detail.html'
	context_object_name = 'product'
	slug_field = 'slug'
	slug_url_kwarg = 'slug'

	def dispatch(self, request, *args, **kwargs):
		store = _platform_store()
		slug = kwargs.get(self.slug_url_kwarg)
		product = (
			Product.objects
			.filter(store=store, slug=slug)
			.select_related('category')
			.first()
		)
		if product is None:
			raise Http404('No such product.')
		return HttpResponseRedirect(
			reverse('stores:shop_product_detail', args=[store.slug, product.slug])
		)

	def get_queryset(self):
		# Unreachable while dispatch always redirects, so it is scoped anyway:
		# an unscoped queryset here would become a live cross-shop leak the
		# moment the redirect was removed, which is exactly the kind of change
		# this file is asked to survive.
		from .models import ProductReview
		return Product.objects.filter(store=_platform_store()).select_related('category').prefetch_related(
			'variants',
			'images',
			Prefetch('reviews', queryset=ProductReview.objects.select_related('user'))
		)

	def get_context_data(self, **kwargs):
		context = super().get_context_data(**kwargs)
		context['related_products'] = (
			_shop_published_products(self.object.store)
			.filter(category=self.object.category)
			.exclude(id=self.object.id)
			.select_related('category')
			.annotate(
				avg_rating=Avg('reviews__rating'),
				review_count=Count('reviews', distinct=True),
			)[:4]
		)
		context['page_title'] = self.object.name
		
		# Check if product is in user's wishlist
		if self.request.user.is_authenticated:
			try:
				from users.models import Wishlist
				wishlist = Wishlist.objects.filter(user=self.request.user).prefetch_related('products').first()
				context['in_wishlist'] = wishlist and wishlist.products.filter(id=self.object.id).exists()
			except:
				context['in_wishlist'] = False
		else:
			context['in_wishlist'] = False
		
		# Get product reviews
		from .forms import ProductReviewForm
		reviews = self.object.reviews.all()
		context['reviews'] = reviews
		context['review_form'] = ProductReviewForm()
		
		# Check if user has already reviewed this product
		if self.request.user.is_authenticated:
			context['user_has_reviewed'] = reviews.filter(user_id=self.request.user.id).exists()
		else:
			context['user_has_reviewed'] = False
		
		# Track product view activity
		user = self.request.user
		if user.is_authenticated:
			try:
				from users.models_activity import Activity
				Activity.objects.create(user=user, activity_type='view', product=self.object)
			except Exception:
				pass
		# Add all images for the product (main + ProductImage)
		images = list(self.object.images.all())
		if self.object.image:
			images = [self.object.image] + images

		def _image_url(item):
			if hasattr(item, 'url'):
				return item.url
			if hasattr(item, 'image') and getattr(item.image, 'url', None):
				return item.image.url
			return None

		context['product_images'] = [
			{'url': _image_url(img)} for img in images if _image_url(img)
		]
		# Variant helpers for template logic
		try:
			variants = list(self.object.variants.all())
			context['has_variants'] = bool(variants)
			context['variants_in_stock'] = any(v.stock > 0 for v in variants)
			variant_stock = sum(v.stock for v in variants)
			self.object.display_stock = (self.object.stock or 0) + variant_stock
		except Exception:
			context['has_variants'] = False
			context['variants_in_stock'] = False
			self.object.display_stock = self.object.stock or 0
		return context

def test_products(request):
	return HttpResponse('Products app is working!')


def search(request):
	query = request.GET.get('q', '').strip()
	# Marketplace search: a term should match products from any opted-in shop,
	# not just the platform's own catalogue. Eligibility (active shop, shop
	# opted into the catalog, product not opted out/paused) is enforced once in
	# stores/publication.catalog_published_products so the global search cannot
	# advertise anything a customer could not actually buy.
	from stores.publication import catalog_published_products
	products = catalog_published_products().select_related('store', 'category').prefetch_related('variants', 'images').annotate(
		avg_rating=Avg('reviews__rating'),
		review_count=Count('reviews', distinct=True)
	).distinct()
	# Same term-matching rules as the shop page, so both entry points agree
	products = filter_products_by_search(products, query)

	# Apply same filters as ShopListView
	category_slugs = request.GET.getlist('category')
	stock = request.GET.get('stock')
	price = request.GET.get('price')
	if category_slugs:
		# Categories are addressed by primary key so the same slug in two shops
		# can't cross-filter; fall back to slug only if a value isn't a pk.
		cat_query = Q()
		for value in category_slugs:
			if value.isdigit():
				cat_query |= Q(category__pk=int(value))
			else:
				cat_query |= Q(category__slug=value)
		products = products.filter(cat_query)
	if stock == 'in':
		products = products.filter(stock__gt=0)
	elif stock == 'out':
		products = products.filter(stock__lte=0)
	if price == 'asc':
		products = products.order_by('price')
	elif price == 'desc':
		products = products.order_by('-price')
	else:
		products = products.order_by('-created_at')

	# Pagination (simple) - reuse ListView pagination behaviour manually
	from django.core.paginator import Paginator
	paginator = Paginator(products, 12)
	page = request.GET.get('page')
	products_page = paginator.get_page(page)

	# The filter sidebar reflects the categories actually present in the
	# results (cross-shop), so a marketplace search offers the categories that
	# matched rather than only the platform shop's taxonomy.
	categories_with_products = (
		Category.objects
		.filter(pk__in=products.values('category_id'))
		.annotate(product_count=Count('products', distinct=True))
		.order_by('name')
	)

	context = {
		'query': query,
		'products': products_page,
		'categories': categories_with_products,
		'selected_categories': category_slugs,
		'stock': stock,
		'price': price,
	}
	return render(request, 'products/search_results.html', context)


from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect
from django.contrib import messages
from .forms import ProductReviewForm
from .models import ProductReview, ReviewHelpful
from orders.models import Order

@login_required
def submit_review(request, slug):
	"""Submit a product review.

	Scoped to the platform's own store, like the legacy product page it belongs
	to. Unscoped, `Product.objects.get(slug=...)` both raises when two shops
	share a slug and would let a review be written against another shop's
	product from a URL that names no shop at all.
	"""
	from stores.utils import get_default_store
	product = get_object_or_404(Product, store=get_default_store(), slug=slug)
	
	# Check if user has already reviewed
	existing_review = ProductReview.objects.filter(product=product, user=request.user).first()
	if existing_review:
		messages.warning(request, 'You have already reviewed this product.')
		return redirect('products:product_detail', slug=slug)
	
	if request.method == 'POST':
		form = ProductReviewForm(request.POST)
		if form.is_valid():
			review = form.save(commit=False)
			review.product = product
			review.user = request.user
			
			# Check if this is a verified purchase
			has_purchased = Order.objects.filter(
				user=request.user,
				items__product=product,
				status__in=['Delivered', 'Shipped']
			).exists()
			review.verified_purchase = has_purchased
			
			review.save()
			messages.success(request, 'Thank you for your review!')
			return redirect('products:product_detail', slug=slug)
		else:
			messages.error(request, 'Please correct the errors below.')
	
	return redirect('products:product_detail', slug=slug)


@login_required
def mark_review_helpful(request, review_id):
	"""Mark a review as helpful"""
	review = get_object_or_404(ProductReview, id=review_id)
	
	# Check if user already marked as helpful
	helpful, created = ReviewHelpful.objects.get_or_create(review=review, user=request.user)
	
	if created:
		review.helpful_count += 1
		review.save()
		messages.success(request, 'Thank you for your feedback!')
	else:
		# Remove the helpful mark
		helpful.delete()
		review.helpful_count = max(0, review.helpful_count - 1)
		review.save()
		messages.info(request, 'Removed your helpful vote.')
	
	return redirect('products:product_detail', slug=review.product.slug)

from django.http import Http404

def quick_view_product(request, pk):
    """AJAX quick view for a product (modal).

    Resolved within the shop whose page asked for it. The caller passes
    ``?shop=<slug>``, which is the shop of the page the customer is standing
    on, so the eye icon on a vendor's shop returns that vendor's product.

    This used to search the platform's own store and nothing else, so on every
    vendor page the lookup 404'd and the modal reported "Sorry, that product is
    no longer available" for products that plainly existed.

    The shop scope is a FILTER, not a lookup shortcut: a product id belonging
    to some other shop still 404s, so this cannot be used to read across shops.
    With no ``shop`` given the behaviour is unchanged, which is what the
    platform catalogue relies on.

    A quick view is a read-only preview, so it deliberately ignores shop status:
    an owner looking at their own draft shop can open its products. Ordering is
    a separate question, answered by add_to_cart.
    """
    from stores.models import Store
    from stores.utils import get_default_store

    shop_slug = (request.GET.get('shop') or '').strip()
    queryset = Product.objects.select_related('category').prefetch_related(
        'variants', 'images', 'reviews')

    if shop_slug:
        shop = Store.objects.filter(slug=shop_slug).first()
        if shop is None:
            if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.GET.get('ajax'):
                return JsonResponse({'error': 'not_found'}, status=404)
            raise Http404("No such shop")
        queryset = queryset.filter(store=shop)
    else:
        queryset = queryset.filter(store=get_default_store())

    product = queryset.filter(pk=pk).first()
    if product is None:
        if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.GET.get('ajax'):
            return JsonResponse({'error': 'not_found'}, status=404)
        raise Http404("Product does not exist")

    # You can customize the context as needed
    images = [
        image for image in product.images.all()
        if image.image and getattr(image.image, 'name', None)
    ]
    primary_image = product.primary_image
    gallery_images = []
    seen_image_urls = set()
    for image in [primary_image] + images if primary_image else images:
        gallery_image = getattr(image, 'image', image)
        image_url = getattr(gallery_image, 'url', None)
        if image_url and image_url not in seen_image_urls:
            gallery_images.append(gallery_image)
            seen_image_urls.add(image_url)

    context = {
        'product': product,
        'images': images,
        'gallery_images': gallery_images,
        'primary_image': primary_image,
        'category': product.category,
        'price': product.price,
        'stock': product.display_stock if hasattr(product, 'display_stock') else product.stock,
        'average_rating': product.average_rating(),
        'review_count': product.review_count(),
    }
    if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.GET.get('ajax'):
        html = render_to_string('products/_quick_view_modal.html', context, request=request)
        return JsonResponse({'html': html})
    # fallback: render as a page (for debugging)
    return render(request, 'products/_quick_view_modal.html', context)
