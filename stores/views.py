"""Public, store-scoped shop pages.

Every view here reads the shop from the URL and scopes every query to it.
None of these views may ever fall back to an unscoped queryset: an anonymous
visitor on shop A's pages must not be able to see shop B's products, which is
the failure mode the whole tenant layer exists to prevent.

Which of a shop's own products may be listed comes from
``stores.publication.shop_published_products``, not from a filter written here,
so a product the operator has paused disappears from every shop listing at once
rather than from whichever page happened to remember the rule.
"""

from django.conf import settings
from django.core.cache import cache
from django.http import FileResponse, Http404
from django.shortcuts import render
from django.urls import reverse
from django.utils.decorators import method_decorator
from django.views.generic import ListView, TemplateView

from products.models import Product

from .models import Store, StoreStatus
from .publication import shop_published_products
from .resolvers import ShopUnavailable, resolve_shop
from .scopes import vendor_scope


class ShopScopedMixin:
	"""Resolve the shop from the URL and expose it as self.store."""

	shop_url_kwarg = 'shop_slug'

	# Views where simply looking at the shop counts as visiting it. The
	# storefront and a product page are the two a customer actually lands on
	# from the marketplace or a search result; the contact and about pages are
	# not, because reaching those means they are already engaged.
	remembers_visit = False

	def remember_visit(self):
		"""Note this shop as the customer's most recently viewed storefront.

		Only ever called for a signed-in customer — see
		`stores.context_processors.remember_shop_visit`, which declines
		everyone else. Wrapped because a failure here must not take a
		storefront down: the visit trail is a convenience, not a requirement.
		"""
		if not self.remembers_visit:
			return
		try:
			from .context_processors import remember_shop_visit
			remember_shop_visit(self.request, self.store)
		except Exception:
			pass

	def dispatch(self, request, *args, **kwargs):
		slug = kwargs.get(self.shop_url_kwarg)
		try:
			self.store = resolve_shop(slug)
		except ShopUnavailable as exc:
			return render(
				request,
				'stores/shop_unavailable.html',
				{'shop': exc.store, 'powered_by': settings.SITE_NAME if hasattr(settings, 'SITE_NAME') else 'Olid Stores'},
				status=404,
			)
		kwargs[self.shop_url_kwarg] = self.store.slug
		# Public storefront context only. Distinct from the vendor-side
		# request.store that the scoping decorator owns: this says which shop a
		# customer is browsing, not what a vendor may manage.
		request.shop = self.store
		self.args = args
		self.kwargs = kwargs
		response = super().dispatch(request, *args, **kwargs)
		# Recorded after dispatch, and only on a 200, so a redirect (a suspended
		# shop, a canonical slug correction) records the shop the customer
		# actually landed on rather than the one they asked for. An in-shop
		# AJAX filter refresh is also a 200; it names the same shop, so
		# re-recording it is harmless.
		if getattr(response, 'status_code', 500) == 200:
			self.remember_visit()
		return response

	def get_shop_cache_key(self, suffix):
		return f'shop_{suffix}_{self.store.pk}'


class ShopCatalogView(ShopScopedMixin, ListView):
	remembers_visit = True

	"""A shop's storefront, rendered with the platform catalog's own template.

	This view used to render ``stores/shop_home.html``, a much plainer page: a
	heading, a row of category pills and a bare product grid with no add-to-cart
	affordance. That made a vendor's shop look like a different website from
	Olid Stores' own shop, when the intent is that they are the same shop front
	with a different set of products behind it.

	So both surfaces now render ``templates/products/shop.html``. One template,
	two datasets. The catalog supplies the platform's own products; this supplies
	one vendor's. Keeping a second copy of a 3,000-line page is how the two
	drifted apart in the first place - the moment the catalog was restyled, the
	vendor page silently kept the old look.

	Product cards on that template are driven by product id (add to cart, quick
	view and wishlist all post by id), and category filtering is client side, so
	the same markup works unchanged for a single shop.
	"""

	# The catalog template, not a vendor-specific one. See the class docstring.
	template_name = 'products/shop.html'
	context_object_name = 'products'
	paginate_by = 24

	def get_base_queryset(self):
		"""Published products of THIS shop, with the annotations the cards read."""
		from django.db.models import Avg, Count

		return (
			shop_published_products(self.store)
			.defer('description')
			.select_related('category')
			.prefetch_related('variants', 'images')
			.annotate(
				avg_rating=Avg('reviews__rating'),
				review_count=Count('reviews', distinct=True),
			)
		)

	def get_queryset(self):
		from products.views import filter_products_by_search

		qs = self.get_base_queryset()

		search = self.request.GET.get('search')
		if search:
			qs = filter_products_by_search(qs, search)

		category_slug = self.request.GET.get('category')
		if category_slug:
			# Scoped to this shop on purpose. Category slugs are unique per shop,
			# so an unscoped get() raises MultipleObjectsReturned the moment two
			# shops share a category name.
			category = self.store.categories.filter(slug=category_slug).first()
			qs = qs.filter(category=category) if category else qs.none()

		stock = self.request.GET.get('stock')
		if stock in ('in', 'in_stock'):
			qs = qs.filter(stock__gt=0)
		elif stock in ('out', 'out_of_stock'):
			qs = qs.filter(stock__lte=0)

		min_price = self.request.GET.get('min_price')
		if min_price:
			try:
				qs = qs.filter(price__gte=float(min_price))
			except (TypeError, ValueError):
				pass

		max_price = self.request.GET.get('max_price')
		if max_price:
			try:
				qs = qs.filter(price__lte=float(max_price))
			except (TypeError, ValueError):
				pass

		min_rating = self.request.GET.get('min_rating')
		if min_rating:
			try:
				qs = qs.filter(avg_rating__gte=float(min_rating))
			except (TypeError, ValueError):
				pass

		sort = self.request.GET.get('sort')
		if sort == 'price_asc':
			qs = qs.order_by('price')
		elif sort == 'price_desc':
			qs = qs.order_by('-price')
		elif sort == 'name':
			qs = qs.order_by('name')
		else:
			qs = qs.order_by('-created_at')

		return qs

	def get_showcase_products(self):
		from stores.models import ShopShowcase
		items = list(ShopShowcase.objects.filter(store=self.store).select_related('product').order_by('position'))
		products = []
		for it in items:
			p = it.product
			if p.store_id != self.store.pk:
				continue
			if not getattr(p, 'is_active', True):
				continue
			if not p.is_in_stock():
				continue
			if not (p.image and getattr(p.image, 'name', None)):
				continue
			products.append(p)
		if products:
			return products[:10]
		qs = self.store.products.filter(stock__gt=0).exclude(image='').exclude(image__isnull=True).order_by('-created_at')[:6]
		return list(qs)

	def get_context_data(self, **kwargs):
		from django.db.models import Count

		context = super().get_context_data(**kwargs)

		page_obj = context.get('page_obj')
		if page_obj is not None:
			context['products'] = page_obj

		context['shop'] = self.store
		context['showcase_products'] = self.get_showcase_products()
		context['categories'] = list(
			self.store.categories
			.annotate(product_count=Count('products'))
			.order_by('name')[:11]
		)
		context['total_products'] = (
			context['products'].paginator.count
			if hasattr(context.get('products'), 'paginator') else 0
		)
		context['suggested_products'] = list(
			self.get_base_queryset().select_related('category').order_by('-created_at')[:6]
		)

		context['search_query'] = self.request.GET.get('search', '')
		context['min_price'] = self.request.GET.get('min_price', '')
		context['max_price'] = self.request.GET.get('max_price', '')
		context['min_rating'] = self.request.GET.get('min_rating', '')

		# The catalog template's "Reset filters" links point at the platform
		# shop. On a vendor page that would silently drop the shopper out of the
		# vendor they were browsing, so the view supplies its own URL.
		context['shop_home_url'] = reverse('stores:shop_home', args=[self.store.slug])

		# Banner background video for hero section (same global banner the admin sets)
		from core.views import _get_sitecontent
		banner = _get_sitecontent('homepage_banner')
		context['banner_background_video'] = banner.background_video if banner else None

		return context

	def render_to_response(self, context, **response_kwargs):
		request = self.request
		if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.GET.get('ajax'):
			context['layout_class'] = (
				'list-layout' if request.GET.get('layout', '') == 'list' else ''
			)
			return render(request, 'products/_product_grid_partial.html', context)
		return super().render_to_response(context, **response_kwargs)


class ShopHomeView(ShopCatalogView):
	"""A shop's own front page: its products, and nothing else."""

	def get_queryset(self):
		return super().get_queryset()


class ShopCategoryView(ShopCatalogView):
	"""A shop's category page.

	The category must belong to this shop. A slug that exists in another shop
	is a 404 here, not a redirect and not an empty page, so a customer cannot
	probe another shop's taxonomy by guessing URLs.

	Renders the same template as the shop's front page, so filtering by category
	does not change the design. Only the queryset narrows.
	"""

	def get_queryset(self):
		self.category = self.store.categories.filter(
			slug=self.kwargs.get('category_slug'),
		).first()
		if self.category is None:
			raise Http404('No such category in this shop.')
		return super().get_queryset().filter(category=self.category)

	def get_context_data(self, **kwargs):
		context = super().get_context_data(**kwargs)
		context['category'] = self.category
		return context


class ShopProductDetailView(ShopScopedMixin, ListView):
	remembers_visit = True

	"""A product page inside its own shop, shop-branded."""

	template_name = 'stores/shop_product_detail.html'
	context_object_name = 'related_products'
	paginate_by = 4

	def get_queryset(self):
		# The product is looked up through the shop's own publication rule, not a
		# hand-written filter. Two things were wrong with the old version: it
		# hardcoded is_sample=False, so while demo rows are published the catalog
		# advertised a product whose own page then 404'd; and it ignored the
		# pause and catalog flags, so a paused product still had a page. Reading
		# the rule means a product page can only ever exist for something this
		# shop actually publishes, and it cannot drift from the catalog again.
		self.product = (
			shop_published_products(self.store)
			.filter(slug=self.kwargs.get('slug'))
			.first()
		)
		if self.product is None:
			raise Http404('No such product in this shop.')
		self._record_view()
		# Same shop only, and published only. A cross-store "you may also like"
		# widget is the most likely place for a real cross-shop leak, so it is
		# scoped explicitly rather than left to whatever queryset a helper
		# happens to use.
		return (
			shop_published_products(self.store)
			.filter(category=self.product.category)
			.exclude(pk=self.product.pk)
			.order_by('-created_at')[:4]
		)

	def get_context_data(self, **kwargs):
		context = super().get_context_data(**kwargs)
		context['shop'] = self.store
		context['product'] = self.product
		return context

	def _record_view(self):
		"""Note that this customer looked at this product, for this shop.

		Recorded here rather than on the legacy product page, which now only
		redirects and so would never fire.
		"""
		user = self.request.user
		if not user.is_authenticated:
			return
		try:
			from users.models_activity import Activity
			Activity.objects.create(
				user=user, activity_type='view',
				product=self.product, store=self.store,
			)
		except Exception:
			pass


class ShopLookbookView(ShopScopedMixin, ListView):
	"""One shop's own gallery: the photos attached to the products it publishes.

	Renders ``core/gallery.html`` - the platform's own gallery template - with
	this shop's pictures. The template is shared deliberately: a vendor's
	lookbook and Olid Stores' gallery are the same page with a different set of
	photographs behind it, and keeping a second copy of a gallery layout is how
	the two would drift apart.

	Scoped by ``shop_published_products``, the same rule as the storefront, so a
	paused product cannot still appear in its owner's gallery.
	"""

	template_name = 'core/gallery.html'
	context_object_name = 'products'
	paginate_by = 24

	def get_queryset(self):
		# Both empties have to go. `image` is blank=True AND null=True, so a
		# product can hold either '' or None, and `exclude(image='')` leaves the
		# NULL rows in. Those reach the template, where `{{ product.image.url }}`
		# on a None renders an empty src - and the gallery lightbox then opens
		# full-screen on a broken image, which reads as a black page rather than
		# a missing photo. The platform GalleryView excludes both for the same
		# reason.
		return (
			shop_published_products(self.store)
			.exclude(image='')
			.exclude(image__isnull=True)
		)

	def get_context_data(self, **kwargs):
		from products.models import ProductImage

		context = super().get_context_data(**kwargs)
		# The two keys core/gallery.html accepts. Prefer the image rows, which
		# is what the platform view does when a store has ProductImage records.
		context['shop'] = self.store
		context['gallery_images'] = list(
			ProductImage.objects
			.select_related('product')
			.filter(product__in=self.get_queryset())
		)
		context['gallery_products'] = self.get_queryset()
		return context


class ShopContactView(ShopScopedMixin, TemplateView):
	"""One shop's own contact page: its email, phone and social links.

	Those are the details the vendor entered when the shop was created, and they
	are the details a customer standing in that shop needs - not the platform's
	own. The platform ``/contact/`` page cannot do this job because it is a
	single page about Olid Stores.

	The ``show_*`` flags are respected exactly as they are on the product page: a
	vendor who unticked "publish my email" does not get it published here either.
	"""
	template_name = 'stores/shop_contact.html'

	def get_context_data(self, **kwargs):
		context = super().get_context_data(**kwargs)
		store = self.store
		context.update({
			'shop': store,
			'email': store.contact_email if store.show_contact_email else '',
			'phone': store.contact_phone if store.show_contact_phone else '',
			# A free-form {"network": "url"} mapping, so the networks are rendered
			# as they were entered rather than against a fixed list that would
			# quietly drop the ones it does not know about.
			'socials': (store.social_links or {}) if store.show_social_links else {},
			'delivery_settings': store.delivery_settings,
		})
		return context


class ShopAboutView(ShopScopedMixin, TemplateView):
	"""One shop's About page: the shared ``core/about.html``, filled in with
	that shop's story.

	This is a page of its own and is NOT the contact page. The two were briefly
	the same screen, which left a header link labelled "Contact" opening a page
	of prose: a customer looking for a seller's email or phone number was sent
	to an essay instead. Contact is ``ShopContactView`` and lists what the vendor
	typed at signup; this is the about copy.

	``team_members`` is deliberately empty. That section on the platform page
	introduces Olid Stores' staff, and naming the platform's team to a vendor's
	customers would name the wrong people, so the guarded block in the template
	simply does not render.
	"""

	template_name = 'core/about.html'

	def get_context_data(self, **kwargs):
		import json

		context = super().get_context_data(**kwargs)
		store = self.store
		context.update({
			'shop': store,
			'about_title': store.name,
			'about_content': (
				store.description
				or 'Welcome to %s. Get in touch using the details on the contact page.'
					% store.name
			),
			'team_members': [],
			# The platform view emits schema.org JSON for Olid Stores. A shop is
			# an Organization, and the template prints whatever it is handed, so
			# this describes the shop rather than the marketplace.
			'about_structured_data_json': json.dumps({
				'@context': 'https://schema.org',
				'@type': 'Store',
				'name': store.name,
				'url': '/shops/%s/' % store.slug,
			}),
		})
		return context


class VendorShopPreviewView(ShopCatalogView):
	"""A vendor's own storefront, rendered whatever the shop's status.

	Without this, a new vendor has no way to see their own shop: signup leaves
	the shop a DRAFT, every public shop route refuses a draft, and the one link
	their dashboard offers lands them on a "this shop is not currently available"
	page for a shop that is entirely their own. That reads as broken.

	Everything else is inherited from the storefront, so the preview is the same
	page a customer would get - same template, same filters, same layout - not a
	second, more forgiving version of it.

	Safety rests on the URL having no shop slug in it at all. The shop comes from
	``@vendor_scope()``, which has already resolved it from the session and
	refused anything but the caller's own shop. There is therefore no parameter to
	tamper with, and the public ``/shops/<slug>/`` routes are untouched: this is a
	different view mounted at a different path, not a flag on the public one.
	"""

	@method_decorator(vendor_scope(), name='dispatch')
	def dispatch(self, request, *args, **kwargs):
		# Skip ShopScopedMixin.dispatch, which is the only thing that would call
		# resolve_shop and apply the public status gate. Everything downstream -
		# get_queryset, get_context_data, pagination - is untouched.
		request.shop = request.store
		self.store = request.store
		self.args = args
		self.kwargs = kwargs
		# Record this shop as the caller's most recently viewed storefront.
		# The public dispatch does this after a 200; here the status is always
		# 200 and the shop is always this vendor's own, so there is nothing to
		# gate on - but without it a vendor who only ever uses the preview (their
		# shop is still a draft) never gets a session entry, and the home page's
		# "Continue shopping" strip then shows them a different shop's products.
		try:
			from .context_processors import remember_shop_visit
			remember_shop_visit(request, self.store)
		except Exception:
			pass
		return super(ShopScopedMixin, self).dispatch(request, *args, **kwargs)

	def get_context_data(self, **kwargs):
		context = super().get_context_data(**kwargs)
		# So the page can say it is a preview rather than the live shop.
		context['is_preview'] = True
		return context


class _OwnerPreviewMixin:
	"""Render a public shop page for its owner, whatever the shop's status.

	The public lookbook and contact pages go through ShopScopedMixin, which calls
	resolve_shop and therefore refuses a shop that is not ACTIVE. For the owner of
	a draft that is useless: the gallery and the contact details they wrote are
	exactly the two pages they most want to check before submitting, and both
	dead-ended on "this shop is not currently available".

	As with the storefront preview, the URL carries no shop slug. The shop comes
	from @vendor_scope, already resolved from the session and already refused for
	anyone who is not the owner. There is nothing to tamper with, and the public
	routes are untouched.
	"""

	@method_decorator(vendor_scope(), name='dispatch')
	def dispatch(self, request, *args, **kwargs):
		request.shop = request.store
		self.store = request.store
		self.args = args
		self.kwargs = kwargs
		# Record this shop as the caller's most recently viewed storefront.
		# The public dispatch does this after a 200; here the status is always
		# 200 and the shop is always this vendor's own, so there is nothing to
		# gate on - but without it a vendor who only ever uses the preview (their
		# shop is still a draft) never gets a session entry, and the home page's
		# "Continue shopping" strip then shows them a different shop's products.
		try:
			from .context_processors import remember_shop_visit
			remember_shop_visit(request, self.store)
		except Exception:
			pass
		return super(ShopScopedMixin, self).dispatch(request, *args, **kwargs)

	def get_context_data(self, **kwargs):
		context = super().get_context_data(**kwargs)
		context['is_preview'] = True
		return context


class VendorShopLookbookPreviewView(_OwnerPreviewMixin, ShopLookbookView):
	pass


class VendorShopContactPreviewView(_OwnerPreviewMixin, ShopContactView):
	"""The owner's own contact page, showing everything they entered.

	The public contact page honours the ``show_contact_email``,
	``show_contact_phone`` and ``show_social_links`` flags, because those decide
	what a CUSTOMER may see. They must not also hide the details from the person
	who typed them in: a vendor whose phone does not appear on their own contact
	page cannot check what they submitted before asking for approval, which is
	the whole reason this preview exists.
	"""

	def get_context_data(self, **kwargs):
		context = super().get_context_data(**kwargs)
		store = self.store
		context.update({
			'email': store.contact_email or '',
			'phone': store.contact_phone or '',
			'socials': store.social_links or {},
		})
		return context


class VendorShopAboutPreviewView(_OwnerPreviewMixin, ShopAboutView):
	"""The owner's own About page, before the shop is public.

	Same reason the contact and lookbook previews exist: the public shop pages
	refuse a shop that is not ACTIVE, which is exactly the shop whose pages its
	owner wants to read before submitting for approval.
	"""


@vendor_scope(allow_superuser=True, store_slug_kwarg='shop_slug')
def kyc_document_view(request, shop_slug):
	"""Serve a vendor's identity document to that vendor or a superuser.

	@vendor_scope already checked that a member's own shop matches the slug in
	the URL, so a vendor naming another shop is refused with a 404. Wrong-store
	access must never be a 403: that confirms the document exists.
	This view never returns a public URL, and the storage refuses to produce one.
	"""
	if not request.store.kyc_document:
		raise Http404('No document on file.')

	try:
		return FileResponse(
			request.store.kyc_document.open('rb'),
			as_attachment=True,
			filename=request.store.kyc_document_name or 'kyc-document',
		)
	except (FileNotFoundError, OSError):
		raise Http404('No document on file.')
