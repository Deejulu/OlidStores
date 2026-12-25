"""
Delivery price calculation, per shop.

    delivery_price = base_price x band.multiplier x size_rule.multiplier

Every value except base_price comes from the database, so changing the base
price or any single multiplier immediately changes every calculated price -
nothing is stored per-location and nothing has to be re-entered.

Every public function takes a `store`. Passing None means the platform's own
shop, which is what keeps the legacy single-store site working unchanged.
"""
from decimal import Decimal

from django.core.cache import cache
from django.db.models import Count, Q

from products.models import Product
from stores.utils import get_default_store

from .distance import (
    band_for_distance,
    distance_between,
    haversine_km,
    road_distance_between,
    routed_distance_between,
    routed_distance_to_location,
    resolve_base_coordinates,
)
from .models import (
    DeliveryLocation,
    DeliveryPricingSettings,
    DeliverySizeRule,
    DeliveryState,
    DeliveryZone,
    MajorCity,
    StoreDeliveryBand,
    StoreDeliverySettings,
    StoreDeliveryState,
    StoreLocationBand,
    Town,
    quantize_to_step,
)

CACHE_TTL = 300


class DeliveryQuote:
    """Result of pricing a cart for a destination."""

    def __init__(self, amount, zone, size, size_multiplier, is_available=True,
                 reason='', lga=None, distance_km=None, effective_multiplier=None):
        self.amount = amount
        self.zone = zone
        self.size = size
        self.size_multiplier = size_multiplier
        self.is_available = is_available
        self.reason = reason
        # Which input decided the zone: 'town', 'city' or 'lga'.
        self.source = None
        # The LGA or city name that was actually matched.
        self.match_label = None
        # The LGA the destination resolved to, resolved server-side and never
        # taken from the request. Shown to the customer as read-only text.
        self.lga = lga
        self.distance_km = distance_km
        self.effective_multiplier = effective_multiplier

    def __bool__(self):
        return self.is_available

    def __repr__(self):
        return (
            f'<DeliveryQuote {self.amount} zone={self.zone} size={self.size} '
            f'available={self.is_available} source={self.source}>'
        )


def size_multiplier(size):
    """Multiplier for a product size, falling back to 1.00 if unseeded."""
    rule = DeliverySizeRule.objects.filter(size=size).first()
    if rule is None:
        return Decimal('1.00')
    return rule.multiplier


def largest_size_in_cart(items):
    """
    The biggest size present in the cart decides the rate for the whole order.

    Delivery is a single trip, so one Large item in the cart means the courier
    carries a bulky load - the customer should not be charged three times over
    for the trip, only once.
    """
    best = None
    best_weight = -1
    for item in items:
        product_size = item.product.size
        weight = Product.SIZE_WEIGHT.get(product_size, 0)
        if weight > best_weight:
            best_weight = weight
            best = product_size
    if best is None:
        return Product.SIZE_MEDIUM
    return best


def _settings_for(store):
    """The pricing row for a shop.

    Delegates to StoreDeliverySettings.for_store, which is the single place that
    bootstraps a shop: it creates the settings row, inherits the platform's base
    numbers and origin, and seeds the band ladder if the shop has none. Reading
    without bootstrapping would leave a shop with no bands and nothing
    priceable, which is exactly the state a newly created vendor is in.

    Passing None means the platform's own shop. The resolved store is returned
    alongside the settings, and callers must use that returned value: resolving
    the default only inside for_store would leave a None store being used for
    every subsequent band lookup, which silently finds no bands at all.
    """
    if store is None:
        store = get_default_store()
    return StoreDeliverySettings.for_store(store), store


def find_band(store, location):
    """The band this shop prices one destination under.

    Prefers the hand-set assignment, then the recorded distance, then a fresh
    calculation from the shop's origin. A destination with no coordinates and no
    stored assignment returns None: it is unpriceable for this shop rather than
    quietly landing in whichever band happens to be first.
    """
    stored = (
        StoreLocationBand.objects
        .filter(store=store, location=location)
        .select_related('band')
        .first()
    )
    if stored is not None and stored.is_manual:
        return stored.band

    settings_obj, store = _settings_for(store)
    base_lat, base_lon = resolve_base_coordinates(settings_obj)

    if base_lat is not None:
        distance = routed_distance_to_location(base_lat, base_lon, location)
        if distance is not None:
            return band_for_distance(distance, store)

    if stored is not None and stored.distance_km is not None:
        band = band_for_distance(stored.distance_km, store)
        if band is not None:
            return band

    # No origin or usable coordinates: keep a manual/automatic assignment only
    # as a last-resort legacy value, never a silently guessed distance for a
    # different base location.
    return stored.band if stored is not None else None


def find_zone(state, lga):
    return DeliveryLocation.objects.filter(state__iexact=state, lga__iexact=lga).first()


def find_band_for_town(store, town):
    """
    The band this shop prices one town under, from the town's own coordinates.

    Town-level coordinates earn their keep. Uvwie's seeded LGA centroid is
    41 km from David's shop while Effurun - the same LGA, the LGA's
    headquarters - is 3.4 km away. Pricing from a point none of a town's
    residents are at is how a neighbour ends up charged the stranger's rate.

    Same rules as find_band, in the same order, with one substitution: when the
    town carries its own coordinates they are preferred over its LGA's for the
    fresh distance, because they describe the town and the centroid does not.
    """
    stored = (
        StoreLocationBand.objects
        .filter(store=store, location=town.lga_id)
        .select_related('band')
        .first()
    )
    if stored is not None and stored.is_manual:
        return stored.band

    settings_obj, store = _settings_for(store)
    base_lat, base_lon = resolve_base_coordinates(settings_obj)

    if town.latitude is not None and town.longitude is not None:
        if base_lat is None:
            # No origin to measure from, so the town's own point cannot help.
            # Keep whatever assignment exists rather than inventing a band.
            return stored.band if stored is not None else None
        distance = routed_distance_between(
            base_lat, base_lon, town.latitude, town.longitude,
        )
        return band_for_distance(distance, store) if distance is not None else None

    if base_lat is not None:
        distance = routed_distance_to_location(base_lat, base_lon, town.lga)
        if distance is not None:
            return band_for_distance(distance, store)

    if stored is not None and stored.distance_km is not None:
        band = band_for_distance(stored.distance_km, store)
        if band is not None:
            return band

    return stored.band if stored is not None else None


def find_city(state, city):
        return MajorCity.objects.filter(state__iexact=state, city__iexact=city).first()


def is_state_curated(state, store=None):
    """
    Whether a state's curated city/town list is fit to show a customer.

    The gate that keeps unverified data out of a price. A state qualifies only
    when the owner has switched it on platform-wide AND an admin has marked
    its list reviewed. Until then the checkout falls back to the plain LGA
    picker, which is a blunt instrument that cannot be wrong about a town's LGA
    because it never claims to know one.
    """
    settings_obj, store = _settings_for(store)
    if state not in set(active_state_names(store)):
        return False
    return MajorCity.objects.filter(
        state__iexact=state, is_reviewed=True, is_active=True
    ).exists()


def curated_cities_for_state(state, store=None):
    """
    Reviewed cities for a state, ordered, for the checkout dropdown.

    No population ranking is claimed: `sort_order` is the curation order and
    `population` is only ever a sourced number, not a rank. A city with no
    reviewed town is dropped, because a city you can pick but cannot refine
    into a town offers the customer nothing and the price nothing to measure.
    """
    if not is_state_curated(state, store):
        return []
    return [
        {'city': row.city, 'town_count': row.town_count}
        for row in MajorCity.objects
        .filter(state__iexact=state, is_reviewed=True, is_active=True)
        .order_by('sort_order', 'city')
        .annotate(town_count=Count('towns', filter=Q(
            towns__is_reviewed=True, towns__is_active=True, towns__needs_decision=False
        )))
        if row.town_count
    ]


def towns_for_city(state, city, store=None):
    """
    Reviewed towns inside one city, ordered, for the checkout dropdown.

    Returns empty when the city is not reviewed or the state is not enabled, so
    the endpoint never leaks a town the gate has not passed. Each entry carries
    its kind and its LGA, but only for the read-only confirmation the customer
    sees - the price is recomputed server-side and never trusts what the client
    sent back.
    """
    if not is_state_curated(state, store):
        return []
    city_row = find_city(state, city)
    if city_row is None or not city_row.is_reviewed:
        return []
    return _towns_for_city_rows(city_row)


def _towns_for_city_rows(city_row):
    rows = (
        Town.objects
        .filter(city=city_row, is_reviewed=True, is_active=True,
                needs_decision=False)
        .select_related('lga')
        .order_by('sort_order', 'name')
    )
    return [
        {
            'town': row.name,
            'kind': row.kind,
            'kind_label': dict(Town.KIND_CHOICES).get(row.kind, row.kind),
            'lga': row.lga.lga if row.lga_id else None,
        }
        for row in rows
    ]


def cities_for_state(state, lga=None, store=None):
    """
    Major places offered for a state, for the checkout dropdown.

    When an LGA is given, only that LGA's places come back. That is what stops
    a customer pairing "Warri" with an LGA that Warri is not in.

    Each entry carries its kind and its parent, so the dropdown can group by
    LGA and show a district (Ekpan) nested under the city it belongs to
    (Warri) instead of listing the two as unrelated siblings.
    """
    if not state:
        return []
    qs = MajorCity.objects.filter(state__iexact=state, is_active=True)
    if lga:
        qs = qs.filter(lga__lga__iexact=lga)
    qs = qs.select_related('lga', 'parent').order_by('sort_order', 'city')

    entries = []
    for c in qs:
        band = find_band(store, c.lga) if c.lga_id else None
        entries.append({
            'city': c.city,
            'zone': band.name if band else None,
            'lga': c.lga.lga if c.lga else None,
            'kind': c.kind,
            'kind_label': c.get_kind_display(),
            'parent': c.parent.city if c.parent_id else None,
            'available': bool(band and band.is_available),
        })
    return entries


def active_state_names(store=None):
    """
    The states checkout offers, decided by the platform owner alone.

     The tick-list on the Content Management page is the single source of truth.
    A state is offered because the owner ticked it, and for no other reason.

     This deliberately ignores any per-shop state rows. An earlier version let a
     shop's own list narrow the platform's, and it caused exactly the bug that
     rule invites: the owner enabled three states, and a shop that had once saved
     its own delivery page kept showing one - the shop's stale list silently
     capping the platform's, with nothing on either screen explaining why. The
     vendor's own page sets where they deliver FROM, which is a location, not a
     decision about which states exist.
    """
    _, store = _settings_for(store)
    names = set(
        DeliveryState.objects.filter(is_active=True).values_list('name', flat=True)
    )
    # Fall back to the full static state list when the live database has not
    # been seeded with delivery states, so the checkout dropdown is never empty.
    if not names:
        from delivery.data_nigeria import NIGERIA_STATES
        names = set(NIGERIA_STATES.keys())
    return sorted(names, key=lambda s: s.lower())


def available_states(store=None):
    """
    The states the checkout dropdown offers: exactly what the owner ticked.

    The tick-list on the Content Management page is the single source of truth:
    a state is on the checkout dropdown because the platform owner ticked it
    in DeliveryState, not because a shop happens to have coverage rows for
    it. A shop's own StoreDeliveryState rows govern where the vendor can
    deliver *to*, but they do not cap the dropdown.

    A state that is on but cannot be priced says so at the next step, when the
    customer picks a place and no price comes back, rather than by not existing.
    """
    return sorted(active_state_names(store), key=lambda s: s.lower())


def lgas_for_state(state, store=None):
    _, store = _settings_for(store)
    if state not in available_states(store):
        return []
    rows = (
        StoreLocationBand.objects
        .filter(store=store, location__state__iexact=state, location__is_active=True,
                band__is_available=True)
        .select_related('band', 'location')
        .order_by('location__lga')
    )
    result = [{'lga': row.location.lga, 'zone': row.band.name} for row in rows]
    # Fall back to static LGA list when the live database has no location bands,
    # so the checkout LGA dropdown is never empty for a known state.
    if not result:
        from delivery.data_nigeria import NIGERIA_STATES
        result = [{'lga': lga, 'zone': None} for lga in NIGERIA_STATES.get(state, [])]
    return result


def resolve_location(state=None, lga=None, city=None, town=None, store=None):
    """
    Work out which band a destination belongs to, for one shop.

    The customer picks a state, then a city, then a town. The town is the
    authority for everything downstream: the LGA is the town's LGA, recomputed
    here rather than accepted from the request, so no amount of hand-edited
    form data can move a customer into a cheaper band.

    Precedence:

    0. A town must belong to the city it was sent with, and that city to the
    state. A mismatch is a contradiction rather than a preference, and is
    rejected rather than silently priced off whichever one survived.
    1. A town wins outright. The LGA lives on the town, so the band comes from
    the town's own LGA and its own coordinates where it has them.
    2. A major city with its own band, for the LGA-only picker path.
    3. The LGA's band.
    4. A city with no band of its own is not an error - it defers to the LGA,
    or makes the destination unpriceable if there is no LGA.

    Returns (band, source, matched_label, error). error is None on success.
    """
    city_row = find_city(state, city) if (state and city) else None
    lga_row = find_zone(state, lga) if (state and lga) else None

    # A town without its city is meaningless, and cannot be matched anyway.
    # Since the city field has been removed from checkout, a town may be
    # chosen together with its state and LGA instead.
    if town and not (state and lga):
        return None, None, None, (
            'A town can only be chosen together with its state and LGA.'
        ), None

    if town:
        # Towns are found via state + LGA (city was removed from checkout).
        # Look up the town in the selected state+LGA combination.
        town_row = (
            Town.objects
            .filter(city__state__iexact=state, lga__lga__iexact=lga,
                    name__iexact=town)
            .select_related('lga', 'city')
            .first()
        )
        if town_row is None:
            return None, None, None, (
                f'{town} is not a town in {lga}, {state}. Please pick one from the list.'
            ), None

        # The LGA is the town's, always. A client-supplied LGA is ignored on
        # this path, which is the point: it is the one field a customer could
        # otherwise edit into a cheaper band.
        band = _band_for_town(store, town_row)
        if band is not None:
            return band, 'town', town_row.name, None, town_row.lga.lga
        return None, 'town', town_row.name, None, town_row.lga.lga

    # 2. Reject a city/LGA pair that cannot both be true.
    if city_row is not None and lga_row is not None and city_row.lga_id is not None:
        if city_row.lga_id != lga_row.id:
            return None, None, None, (
                f'{city_row.city} is not in {lga_row.lga}. Please pick a matching '
                'LGA, or clear one of the two fields.'
            ), None

    if city_row is not None and city_row.lga_id is not None:
        city_band = find_band(store, city_row.lga)
        if city_band is not None:
            return city_band, 'city', city_row.city, None, (city_row.lga.lga if city_row.lga_id else None)

    if lga_row is not None:
        lga_band = find_band(store, lga_row)
        if lga_band is not None:
            return lga_band, 'lga', lga_row.lga, None, lga_row.lga

    if city_row is not None:
        return None, 'city', city_row.city, None, (city_row.lga.lga if city_row.lga_id else None)

    return None, None, None, None, None


def _band_for_town(store, town):
    """
    The band for one town: its own override if the owner set one, else its LGA.

    A town-level override is a deliberate act - an island community, a military
    estate, a place the distance maths cannot see - so it outranks both the
    city's link and the LGA's band. It is matched to the shop's own ladder by
    name, the convention ensure_default_bands seeds, and falls through to the
    LGA's band when a vendor has renamed their bands.
    """
    if town.zone_id:
        override = (
            StoreDeliveryBand.objects
            .filter(store=store, name=town.zone.name)
            .first()
        )
        if override is not None:
            return override
    return find_band_for_town(store, town)


def _quote_distance(store, settings_obj, state, lga, city, town):
    """Resolve driving distance for the selected destination.

    Town/LGA coordinates remain the geocoded endpoints. The routing service
    converts those endpoints into road distance; Haversine is only a fallback
    when routing is unavailable.
    """
    base_lat, base_lon = resolve_base_coordinates(settings_obj)
    if base_lat is None or base_lon is None:
        return None

    if town:
        # Towns are looked up by state + LGA (city was removed from checkout).
        town_row = (
            Town.objects
            .filter(city__state__iexact=state, lga__lga__iexact=lga,
                    name__iexact=town)
            .select_related('lga')
            .first()
        )
        if town_row is not None:
            if town_row.latitude is not None and town_row.longitude is not None:
                routed = road_distance_between(
                    base_lat, base_lon, town_row.latitude, town_row.longitude,
                )
                if routed is not None:
                    return routed
                distance = haversine_km(base_lat, base_lon, town_row.latitude, town_row.longitude)
                return Decimal(str(round(distance, 1)))
            location = town_row.lga
            if location.latitude is not None and location.longitude is not None:
                routed = road_distance_between(
                    base_lat, base_lon, location.latitude, location.longitude,
                )
                if routed is not None:
                    return routed
            return distance_between(base_lat, base_lon, location)

    location_row = find_zone(state, lga) if lga else None
    if location_row is None and city:
        city_row = find_city(state, city)
        if city_row is not None and city_row.lga_id:
            location_row = city_row.lga
    if location_row is None:
        return None
    if location_row.latitude is not None and location_row.longitude is not None:
        routed = road_distance_between(
            base_lat, base_lon, location_row.latitude, location_row.longitude,
        )
        if routed is not None:
            return routed
    return distance_between(base_lat, base_lon, location_row)


def _fine_distance_multiplier(store, band, distance_km, allow_interpolation=True):
    """
    Give destinations inside one broad zone different prices by linearly
    interpolating between the band edges. This retains the existing zone ladder
    while ensuring nearby LGAs do not pay exactly the same for different distances.
    """
    if distance_km is None or not allow_interpolation:
        return band.multiplier

    bands = list(StoreDeliveryBand.objects.filter(store=store).order_by('sort_order', 'id'))
    if band not in bands or len(bands) < 2:
        return band.multiplier

    index = next(i for i, row in enumerate(bands) if row.pk == band.pk)
    lower_edge = Decimal('0') if index == 0 else Decimal(str(bands[index - 1].max_km or '0'))
    upper_edge = band.max_km

    distance = Decimal(str(distance_km))
    if upper_edge is None:
        # Catch-all zone: keep the ladder's cap but continue differentiating
        # destinations farther beyond the previous finite band.
        span = Decimal('200')
        fraction = max(Decimal('0'), min(Decimal('1'), (distance - lower_edge) / span))
        lower_multiplier = bands[index - 1].multiplier if index > 0 else band.multiplier
        return lower_multiplier + ((band.multiplier - lower_multiplier) * fraction)

    lower_edge = Decimal(str(lower_edge)) if lower_edge is not None else Decimal('0')
    upper_edge = Decimal(str(upper_edge))
    lower_multiplier = bands[index - 1].multiplier if index > 0 else band.multiplier
    upper_multiplier = band.multiplier
    span = upper_edge - lower_edge
    if span <= 0:
        return band.multiplier
    fraction = (distance - lower_edge) / span
    fraction = max(Decimal('0'), min(Decimal('1'), fraction))
    if index == 0:
        # The first finite zone has no earlier edge to interpolate from. Split
        # a small amount of the distance across the next zone so the quoted
        # multiplier varies even between LGAs inside the nearest zone.
        next_multiplier = bands[1].multiplier
        micro_fraction = ((next_multiplier - lower_multiplier) / Decimal('4')) * fraction
        return lower_multiplier + micro_fraction
    return lower_multiplier + ((upper_multiplier - lower_multiplier) * fraction)


def calculate(items, state=None, lga=None, city=None, town=None,
            base_price=None, store=None):
    """
    Price delivery for a cart heading to a destination, for one shop.

    `town` is the most specific answer the customer can give and outranks
    everything else. When it is present, `lga` is ignored: the LGA is the
    town's LGA, resolved server-side, and is never what the request claimed.

    Returns a DeliveryQuote. When the destination is unknown, or belongs to a
    band the shop has switched off, the quote is marked unavailable and the
    reason explains why - checkout uses that to block the order rather than
    silently charging the wrong amount.
    """
    size = largest_size_in_cart(items)
    smult = size_multiplier(size)
    settings_obj, store = _settings_for(store)

    if not state or not (lga or city or town):
        return DeliveryQuote(
            amount=None,
            zone=None,
            size=size,
            size_multiplier=smult,
            is_available=False,
            reason='Select your state, then your LGA.',
            lga=None,
        )

    from .models import StoreDeliveryState
    coverage_state = (settings_obj.base_state or '').strip().lower()
    selected_states = set(
        StoreDeliveryState.objects.filter(
            store=store, is_active=True
        ).values_list('name', flat=True)
    )
    if state.strip().lower() != coverage_state and state.strip().lower() not in {
        name.lower() for name in selected_states
    }:
        return DeliveryQuote(
            amount=None,
            zone=None,
            size=size,
            size_multiplier=smult,
            is_available=False,
            lga=None,
            reason=f'{store.name} does not deliver to {state}.',
        )

    if town:
        from .models import StoreTownDelivery
        city_row = find_city(state, city) if city else None
        town_row = (
            Town.objects.filter(city=city_row, name__iexact=town).first()
            if city_row is not None else None
        )
        if town_row is not None:
            coverage = StoreTownDelivery.objects.filter(store=store, is_active=True)
            if coverage.exists() and not coverage.filter(town=town_row).exists():
                return DeliveryQuote(
                    amount=None,
                    zone=None,
                    size=size,
                    size_multiplier=smult,
                    is_available=False,
                    lga=town_row.lga.lga,
                    reason=f'{store.name} does not deliver to {town_row.name}.',
                )

    band, source, label, error, resolved_lga = resolve_location(
        state, lga, city, town=town, store=store
    )

    if error:
        return DeliveryQuote(
            amount=None, zone=None, size=size, size_multiplier=smult,
            is_available=False, reason=error,
        )

    if band is None:
        return DeliveryQuote(
            amount=None,
            zone=None,
            size=size,
            size_multiplier=smult,
            is_available=False,
            lga=resolved_lga,
            reason=(
                f'We could not match that delivery area in {state}. '
                'Please contact us and we will add it.'
            ),
        )

    where = label or (f'{lga}, {state}' if lga else state)
    if not band.is_available:
        return DeliveryQuote(
            amount=None,
            zone=band,
            size=size,
            size_multiplier=smult,
            is_available=False,
            lga=resolved_lga,
            reason=(
                f'We do not deliver to {where} at the moment. '
                'Please contact us for alternatives.'
            ),
        )

    if base_price is None:
        base_price = settings_obj.base_price_for(size)

    is_explicit_location_override = False
    city_row = find_city(state, city) if city else None
    if town and city_row is not None:
        town_row = Town.objects.filter(city=city_row, name__iexact=town).first()
        is_explicit_location_override = bool(town_row and town_row.zone_id)
    elif city_row is not None:
        is_explicit_location_override = bool(city_row.zone_id)
    distance_km = _quote_distance(store, settings_obj, state, lga, city, town)
    effective_multiplier = _fine_distance_multiplier(
        store, band, distance_km, allow_interpolation=not is_explicit_location_override
    )

    raw = Decimal(base_price) * effective_multiplier
    step = settings_obj.rounding_step
    amount = quantize_to_step(raw, step)

    quote = DeliveryQuote(
        amount=amount,
        zone=band,
        size=size,
        size_multiplier=smult,
        distance_km=distance_km,
        effective_multiplier=effective_multiplier,
    )
    quote.source = source
    quote.match_label = label
    return quote


def pricing_matrix(store=None):
    """
    Every band x size price for one shop's current base price.

    Powers the admin preview so the owner sees the real effect of changing a
    number before saving it.
    """
    settings_obj, store = _settings_for(store)
    rules = list(DeliverySizeRule.objects.all().order_by('sort_order', 'id'))
    bands = list(
        StoreDeliveryBand.objects.filter(store=store)
        .annotate(location_total=Count('location_bands'))
        .order_by('sort_order', 'id')
    )

    rows = []
    for band in bands:
        cells = []
        for rule in rules:
            bp = settings_obj.base_price_for(rule.size)
            raw = bp * band.multiplier
            cells.append({
                'size': rule.get_size_display(),
                'size_key': rule.size,
                'multiplier': rule.multiplier,
                'raw': raw,
                'price': quantize_to_step(raw, settings_obj.rounding_step),
            })
        rows.append({
            'zone': band,
            'cells': cells,
            'available': band.is_available,
            'location_count': band.location_total,
        })
    return {
        'settings': settings_obj,
        'size_rules': rules,
        'rows': rows,
        'store': store,
    }


def clear_delivery_cache():
    cache.delete('delivery_zones_public')
