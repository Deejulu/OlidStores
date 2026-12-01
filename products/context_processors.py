import os

from django.core.cache import cache
from django.db.models import Count
from django.urls import reverse

from .models import Category

CACHE_TTL = int(os.getenv('CACHE_TTL', '300'))

# Retained only so old entries are dropped during invalidation. Nothing reads
# this unscoped key any more: a global category list rendered in a shared
# template leaks one shop's taxonomy into another shop's pages.
LEGACY_CACHE_KEY = 'footer_categories'


def _request_store(request):
    """The shop this request is about.

    Shop pages set request.shop themselves, so this costs no extra query. Every
    other page — home, account area, admin, the platform catalog — resolves to
    the default store, which is the only shop that exists until vendors are
    onboarded.
    """
    shop = getattr(request, 'shop', None)
    if shop is not None:
        return shop
    from stores.utils import get_default_store
    return get_default_store()


def _footer_categories(store):
    """Footer category list with product counts, cached per shop.

    The footer renders on every page, so without this cache each navigation
    pays for a needless aggregate query. The cache key is per shop: a single
    shared key would serve one shop's categories to another shop's customers.
    """
    return cache.get_or_set(
        f'{LEGACY_CACHE_KEY}_{store.pk}',
        lambda: list(
            Category.objects.filter(store=store)
            .annotate(product_count=Count('products'))
            .order_by('name')
        ),
        CACHE_TTL,
    )


def invalidate_category_caches(store_id=None):
    """Drop cached category lists.

    Called after any category or product change. Pass store_id to clear one
    shop's key, or omit it to clear every shop's key, which is what the admin
    screens do because they do not know which shop was affected.
    """
    if store_id is not None:
        cache.delete(f'{LEGACY_CACHE_KEY}_{store_id}')
        return
    cache.delete(LEGACY_CACHE_KEY)
    from stores.models import Store
    for pk in Store.objects.values_list('pk', flat=True).iterator():
        cache.delete(f'{LEGACY_CACHE_KEY}_{pk}')


def categories_footer(request):
    store = _request_store(request)
    return {'categories': _footer_categories(store)}


def search_categories(request):
    # Deliberately NOT cached: the search dropdown is required to track live
    # categories, so it must always read current data.
    # See products.tests.SearchViewTests.test_main_search_dropdown_tracks_live_categories.
    # Scoped to the shop the visitor is in, so a shop's own customers only see
    # that shop's categories offered in search.
    store = _request_store(request)
    shop = getattr(request, 'shop', None)
    if shop is not None:
        shop_url = reverse('stores:shop_home', args=[store.slug])
    else:
        shop_url = reverse('products:shop')
    return {
        'shop_url': shop_url,
        'search_categories': list(
            Category.objects.filter(store=store).order_by('name')
        ),
    }
