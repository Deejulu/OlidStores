"""
Distance bands.

Distances are measured from a SHOP's base location out to every other LGA, using
great-circle distance. Each shop's StoreDeliveryBand carries a `max_km` upper
edge, so a destination lands in the first band whose edge covers it.

Before the tenant layer this was one origin and one set of zones, stored on
DeliveryLocation itself. Now each shop has its own bands and its own
StoreLocationBand rows, so two shops in different cities can band the same LGA
differently. The global DeliveryLocation.zone column is kept only for the
default shop's legacy admin screens and is no longer read when pricing.

Design rule, carried over from the original: a destination whose band was set
BY HAND is never reassigned. The owner overriding it is a deliberate act, and
silently reverting it every time the base location moves would make the
override useless.
"""
from decimal import Decimal

from django.db import transaction

from .models import (
    DeliveryLocation,
    DeliveryPricingSettings,
    DeliveryZone,
    StoreDeliveryBand,
    StoreDeliverySettings,
    StoreLocationBand,
)

EARTH_RADIUS_KM = 6371.0088


def haversine_km(lat1, lon1, lat2, lon2):
    """Great-circle distance between two points, in kilometres."""
    from math import asin, cos, radians, sin, sqrt

    lat1, lon1, lat2, lon2 = (float(lat1), float(lon1), float(lat2), float(lon2))
    d_lat = radians(lat2 - lat1)
    d_lon = radians(lon2 - lon1)
    a = (
        sin(d_lat / 2) ** 2
        + cos(radians(lat1)) * cos(radians(lat2)) * sin(d_lon / 2) ** 2
    )
    return 2 * EARTH_RADIUS_KM * asin(min(1.0, sqrt(a)))


def resolve_base_coordinates(settings_obj=None):
    """
    Latitude/longitude of the base location.

    Prefers a city that has its own coordinates, otherwise the base LGA.
    Caches onto the settings row so the admin form does not have to re-derive
    it on every render. Works with either a StoreDeliverySettings row or the
    platform singleton, which have the same base_* field names.
    """
    settings_obj = settings_obj or DeliveryPricingSettings.load()

    if settings_obj.base_latitude is not None and settings_obj.base_longitude is not None:
        return settings_obj.base_latitude, settings_obj.base_longitude

    if not settings_obj.base_state or not settings_obj.base_lga:
        return None, None

    loc = DeliveryLocation.objects.filter(
        state__iexact=settings_obj.base_state,
        lga__iexact=settings_obj.base_lga,
    ).first()
    if loc is None:
        return None, None

    base_town = (settings_obj.base_city or '').strip()
    if base_town:
        from .models import Town
        town = Town.objects.filter(
            city__state__iexact=settings_obj.base_state,
            lga=loc,
            name__iexact=base_town,
            is_active=True,
            is_reviewed=True,
            needs_decision=False,
        ).first()
        if town and town.latitude is not None and town.longitude is not None:
            settings_obj.base_latitude = town.latitude
            settings_obj.base_longitude = town.longitude
            settings_obj.save(update_fields=['base_latitude', 'base_longitude', 'updated_at'])
            return town.latitude, town.longitude

    if loc.latitude is None:
        return None, None

    settings_obj.base_latitude = loc.latitude
    settings_obj.base_longitude = loc.longitude
    settings_obj.save(update_fields=['base_latitude', 'base_longitude', 'updated_at'])
    return loc.latitude, loc.longitude


def base_location_label(settings_obj=None):
    settings_obj = settings_obj or DeliveryPricingSettings.load()
    parts = [p for p in (settings_obj.base_city, settings_obj.base_lga, settings_obj.base_state) if p]
    return ', '.join(parts) if parts else 'Not set'


def band_for_distance(distance_km, store=None):
    """
    The band whose edge covers a distance, for one shop.

    Bands belong to a shop, so the same 40km means something different to two
    shops in different cities. Bands are ordered by their upper edge; the first
    one at or above the distance wins. A band with no edge is the catch-all.
    """
    distance = Decimal(str(distance_km))
    bands = StoreDeliveryBand.objects.filter(store=store).order_by('sort_order', 'id')

    for band in bands:
        if band.max_km is None:
            return band
        if distance <= Decimal(str(band.max_km)):
            return band
    open_ended = bands.filter(max_km__isnull=True).order_by('sort_order', 'id').first()
    if open_ended is not None:
        return open_ended
    return bands.last()


def distance_between(origin_lat, origin_lon, location):
    """Great-circle distance from a shop's origin to one destination, in km."""
    if location is None or location.latitude is None or location.longitude is None:
        return None
    if origin_lat is None or origin_lon is None:
        return None
    return Decimal(str(round(
        haversine_km(origin_lat, origin_lon, location.latitude, location.longitude), 1
    )))


@transaction.atomic
def reassign_bands_from_base(store=None, dry_run=False):
    """
    Recompute every destination's band for ONE shop, from that shop's origin.

    This writes StoreLocationBand rows rather than the platform's
    DeliveryLocation.zone column, because two shops in different cities must be
    able to band the same LGA differently. A destination whose band was set by
    hand is never reassigned, preserving the original zone_source rule.

    Returns a summary dict. Pass dry_run=True to preview without writing.
    """
    settings_obj = StoreDeliverySettings.for_store(store, _skip_recalc=True)
    store = settings_obj.store
    base_lat, base_lon = resolve_base_coordinates(settings_obj)

    summary = {
        'store': str(store),
        'base_state': settings_obj.base_state,
        'base_lga': settings_obj.base_lga,
        'base_city': settings_obj.base_city,
        'base_latitude': base_lat,
        'base_longitude': base_lon,
        'ok': base_lat is not None,
        'processed': 0,
        'skipped_manual': 0,
        'skipped_no_coords': 0,
        'created': 0,
        'changes': [],
    }

    if not summary['ok']:
        summary['error'] = 'Base location has no coordinates. Pick a base LGA first.'
        return summary

    # Cache the shop's band ladder once instead of querying per destination.
    bands = list(StoreDeliveryBand.objects.filter(store=store).order_by('sort_order', 'id'))
    open_ended_band = None
    for b in bands:
        if b.max_km is None:
            open_ended_band = b
            break
    if open_ended_band is None and bands:
        open_ended_band = bands[-1]

    def target_band(distance):
        d = Decimal(str(distance))
        for b in bands:
            if b.max_km is None:
                return b
            if d <= Decimal(str(b.max_km)):
                return b
        return open_ended_band

    # Prefetch existing per-location rows in one query.
    existing_map = {
        row.location_id: row
        for row in StoreLocationBand.objects.filter(store=store).select_related('band')
    }

    to_create = []
    to_update = []
    for loc in DeliveryLocation.objects.all().iterator():
        existing = existing_map.get(loc.id)
        if existing is not None and existing.is_manual:
            summary['skipped_manual'] += 1
            continue

        distance = distance_between(base_lat, base_lon, loc)
        if distance is None:
            summary['skipped_no_coords'] += 1
            continue

        target = target_band(distance)
        if target is None:
            continue

        summary['processed'] += 1
        changed = existing is None or existing.band_id != target.id or existing.distance_km != distance
        if changed:
            summary['changes'].append({
                'lga': loc.lga,
                'state': loc.state,
                'from_band': existing.band.name if existing else None,
                'to_band': target.name,
                'distance_km': distance,
            })
        if dry_run:
            continue
        if existing is None:
            to_create.append(StoreLocationBand(
                store=store,
                location=loc,
                band=target,
                zone_source=StoreLocationBand.SOURCE_AUTO,
                distance_km=distance,
            ))
            summary['created'] += 1
        else:
            existing.band = target
            existing.zone_source = StoreLocationBand.SOURCE_AUTO
            existing.distance_km = distance
            to_update.append(existing)

    if not dry_run:
        if to_create:
            StoreLocationBand.objects.bulk_create(to_create, batch_size=500)
        if to_update:
            StoreLocationBand.objects.bulk_update(
                to_update, ['band', 'zone_source', 'distance_km', 'updated_at'],
                batch_size=500,
            )

    return summary
