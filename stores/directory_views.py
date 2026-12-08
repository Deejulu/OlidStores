"""The public shop directory at /shops/.

This is one of a small, fixed number of deliberately cross-store surfaces: it
lists SHOPS, not products. A shop card is a business the vendor has consented to
publish, so showing one here is not a cross-shop leak.

The queryset is not "all stores". A store has an activation state machine and a
directory opt-in, and both must be honoured, or a suspended shop or a
half-onboarded vendor with no payout account would appear publicly.

Its cache key is GLOBAL, not per shop. That is correct here and is the single
exception to the rule that every other page namespaces its cache keys by store.
Applying the per-store rule here would break the directory by making it per
store, which is the opposite of what this page is.
"""

from django.core.cache import cache
from django.core.paginator import EmptyPage, PageNotAnInteger, Paginator
from django.http import Http404
from django.shortcuts import render

from .models import Store, StoreStatus
from .scopes import vendor_mode_enabled

CACHE_TTL = 300
CACHE_KEY = 'shops_directory_v1'

PER_PAGE = 24


def _card_payload():
    """The published shop cards, cached under one global key.

    Only the fields a card actually renders are cached, so a later field added
    to the model cannot leak into the page by accident.
    """
    def build():
        cards = []
        for store in (
            Store.objects
            .filter(status=StoreStatus.ACTIVE, is_listed_in_directory=True)
            .select_related('delivery_settings')
            .order_by('name')
        ):
            settings = store.delivery_settings
            cards.append({
                'pk': store.pk,
                'slug': store.slug,
                'name': store.name,
                'tagline': store.tagline,
                'logo_url': store.logo.url if store.logo else '',
                'base_state': settings.base_state,
                'base_lga': settings.base_lga,
                'base_city': settings.base_city or '',
            })
        return cards

    return cache.get_or_set(CACHE_KEY, build, CACHE_TTL)


def invalidate_directory_cache():
    cache.delete(CACHE_KEY)


def shop_directory(request):
    """List every published shop, with an optional keyword filter."""
    if not vendor_mode_enabled():
        raise Http404('Vendor features are not enabled.')

    query = (request.GET.get('q') or '').strip()
    sort = (request.GET.get('sort') or 'name').lower()

    cards = _card_payload()
    if query:
        needle = query.lower()
        cards = [
            card for card in cards
            if needle in card['name'].lower()
            or (card['tagline'] and needle in card['tagline'].lower())
        ]

    # Sort
    reverse = sort.startswith('-')
    sort_key = sort.lstrip('-')
    if sort_key == 'state':
        cards.sort(key=lambda c: (c['base_state'] or '', c['name']))
    else:
        cards.sort(key=lambda c: c['name'])

    if reverse:
        cards.reverse()

    page_number = request.GET.get('page') or 1
    paginator = Paginator(cards, PER_PAGE)
    try:
        page = paginator.page(page_number)
    except PageNotAnInteger:
        page = paginator.page(1)
    except EmptyPage:
        page = paginator.page(paginator.num_pages)

    return render(request, 'stores/directory.html', {
        'shops': page.object_list,
        'page_obj': page,
        'paginator': paginator,
        'query': query,
        'total_shops': paginator.count,
        'sort': sort_key,
    })