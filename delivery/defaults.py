"""
Canonical default delivery pricing data.

Kept in one place so the data migration (which runs on every fresh install and
on deploy) and the `seed_delivery_zones` management command cannot drift apart.
"""
from decimal import Decimal

from .coords_overrides import coordinates_for
from .data_cities import PLACES
from .data_nigeria import NIGERIA_STATES


def _norm(value):
    """Case/punctuation-insensitive key for matching LGA names."""
    return (value or '').strip().lower().replace('-', ' ').replace('/', ' ')


def _lga_name_index(state):
    """Map normalised LGA name -> real LGA name for a state."""
    return {_norm(lga): lga for lga in NIGERIA_STATES.get(state, {})}


def resolve_city_lga(state, city, index=None):
    """
    Which LGA a place sits in, or None when unknown.

    Only one rule is used: a place sharing a name with an LGA is in that LGA.
    Everything curated is already stated explicitly in PLACES, and guessing
    beyond this would risk linking a place to the wrong LGA - which would then
    wrongly reject a valid order at checkout.
    """
    index = index if index is not None else _lga_name_index(state)
    return index.get(_norm(city))


ZONES = [
    {
        'code': 'zone1',
        'name': 'Zone 1 - Ekpan / Warri',
        'description': 'The base area itself. This is the base price, no uplift.',
        'multiplier': Decimal('1.00'),
        'max_km': Decimal('20.0'),
        'is_available': True,
        'sort_order': 1,
    },
    {
        'code': 'zone2',
        'name': 'Zone 2 - Rest of Warri metro',
        'description': 'Effurun (Uvwie), Warri South West, Warri North, Burutu.',
        'multiplier': Decimal('1.20'),
        'max_km': Decimal('70.0'),
        'is_available': True,
        'sort_order': 2,
    },
    {
        'code': 'zone3',
        'name': 'Zone 3 - Rest of Delta State',
        'description': 'Every other LGA in Delta State: Asaba, Agbor, Sapele, Ughelli, etc.',
        'multiplier': Decimal('1.50'),
        'max_km': Decimal('150.0'),
        'is_available': True,
        'sort_order': 3,
    },
    {
        'code': 'zone4',
        'name': 'Zone 4 - Neighbouring states',
        'description': 'Edo, Anambra, Rivers, Bayelsa and Ondo. Switched off by default.',
        'multiplier': Decimal('2.00'),
        'max_km': Decimal('400.0'),
        'is_available': False,
        'sort_order': 4,
    },
    {
        'code': 'zone5',
        'name': 'Zone 5 - Rest of Nigeria',
        'description': 'All other states and the FCT. Switched off by default.',
        'multiplier': Decimal('3.00'),
        'max_km': None,
        'is_available': False,
        'sort_order': 5,
    },
]

# Which states are switched on for checkout out of the box. Only Delta, to
# match the instruction that the riders do not currently leave the state.
DEFAULT_ACTIVE_STATES = {'Delta'}

SIZE_RULES = [
    {'size': 'small', 'multiplier': Decimal('1.00'), 'sort_order': 1},
    {'size': 'medium', 'multiplier': Decimal('1.30'), 'sort_order': 2},
    {'size': 'large', 'multiplier': Decimal('1.80'), 'sort_order': 3},
]

DEFAULT_BASE_PRICE = Decimal('3000.00')
DEFAULT_ROUNDING_STEP = Decimal('50.00')

# The store's own location. Every distance is measured from here.
DEFAULT_BASE_STATE = 'Delta'
DEFAULT_BASE_LGA = 'Warri South'
DEFAULT_BASE_CITY = 'Ekpan'


def seed_all(DeliveryZone, DeliverySizeRule, DeliveryPricingSettings, DeliveryLocation,
             MajorCity=None, DeliveryState=None, force=False, base_price=None):
    """
    Idempotently create the default pricing data.

    Never overwrites numbers the owner has already edited in the admin -
    only creates rows that are missing. Returns a stats dict.
    """
    stats = {
        'zones_created': 0, 'zones_existing': 0,
        'sizes_created': 0, 'sizes_existing': 0,
        'locations_created': 0, 'locations_existing': 0, 'remapped': 0,
        'cities_created': 0, 'cities_existing': 0,
        'states_created': 0, 'states_existing': 0, 'cities_removed': 0,
        'base_price': None,
    }

    zones = {}
    # This function is called from data migrations, where the model is the
    # historical version and may not yet have every field (max_km was added
    # later). Only pass fields the model actually has, so old migrations that
    # call this keep working.
    zone_fields = {f.name for f in DeliveryZone._meta.get_fields()}

    for spec in ZONES:
        kwargs = {k: v for k, v in spec.items() if k in zone_fields}
        zone = DeliveryZone.objects.filter(code=spec['code']).first()
        if zone is None:
            zone = DeliveryZone.objects.create(**kwargs)
            stats['zones_created'] += 1
        else:
            stats['zones_existing'] += 1
            # Backfill a band edge on zones seeded before max_km existed, but
            # never touch one the owner has already set (including "no limit").
            if 'max_km' in zone_fields and zone.max_km is None and spec['max_km'] is not None:
                zone.max_km = spec['max_km']
                zone.save(update_fields=['max_km'])
        zones[spec['code']] = zone

    for spec in SIZE_RULES:
        _, created = DeliverySizeRule.objects.get_or_create(
            size=spec['size'],
            defaults={'multiplier': spec['multiplier'], 'sort_order': spec['sort_order']},
        )
        if created:
            stats['sizes_created'] += 1
        else:
            stats['sizes_existing'] += 1

    settings_fields = {f.name for f in DeliveryPricingSettings._meta.get_fields()}
    settings_obj = DeliveryPricingSettings.objects.filter(pk=1).first()
    if settings_obj is None:
        base_kwargs = {'pk': 1, 'base_price': base_price or DEFAULT_BASE_PRICE,
                       'rounding_step': DEFAULT_ROUNDING_STEP}
        if 'base_state' in settings_fields:
            base_kwargs.update(
                base_state=DEFAULT_BASE_STATE,
                base_lga=DEFAULT_BASE_LGA,
                base_city=DEFAULT_BASE_CITY,
            )
        settings_obj = DeliveryPricingSettings.objects.create(**base_kwargs)
    elif 'base_state' in settings_fields and (not settings_obj.base_state or not settings_obj.base_lga):
        # Older installs predate the base location; fill it in once.
        settings_obj.base_state = settings_obj.base_state or DEFAULT_BASE_STATE
        settings_obj.base_lga = settings_obj.base_lga or DEFAULT_BASE_LGA
        settings_obj.base_city = settings_obj.base_city or DEFAULT_BASE_CITY
        settings_obj.save(update_fields=[
            'base_state', 'base_lga', 'base_city', 'updated_at',
        ])
    elif base_price:
        settings_obj.base_price = base_price
        settings_obj.save(update_fields=['base_price', 'updated_at'])
    stats['base_price'] = settings_obj.base_price

    to_create = []
    # Same historical-model guard as above: coordinates were added after the
    # first seeding migration ran.
    location_fields = {f.name for f in DeliveryLocation._meta.get_fields()}

    for state, lgas in NIGERIA_STATES.items():
        for lga, (zone_code, lat, lon) in lgas.items():
            lat, lon = coordinates_for(state, lga, lat, lon)
            extra = {}
            if 'latitude' in location_fields:
                extra = {'latitude': lat, 'longitude': lon}

            existing = DeliveryLocation.objects.filter(state=state, lga=lga).first()
            if existing:
                stats['locations_existing'] += 1
                if force:
                    DeliveryLocation.objects.filter(state=state, lga=lga).update(
                        zone=zones[zone_code]
                    )
                    stats['remapped'] += 1
                elif 'latitude' in location_fields and existing.latitude is None and lat is not None:
                    existing.latitude = lat
                    existing.longitude = lon
                    existing.save(update_fields=['latitude', 'longitude'])
            else:
                to_create.append(
                    DeliveryLocation(
                        state=state, lga=lga, zone=zones[zone_code], **extra
                    )
                )

    if to_create:
        # chunked to stay inside SQLite's variable limit during migrations
        for i in range(0, len(to_create), 200):
            DeliveryLocation.objects.bulk_create(to_create[i:i + 200])
        stats['locations_created'] = len(to_create)

    if MajorCity is not None:
        city_fields = {f.name for f in MajorCity._meta.get_fields()}
        by_state = {}
        for state, entries in PLACES.items():
            by_state[state] = entries

        to_create = []
        for state, entries in sorted(by_state.items()):
            index = _lga_name_index(state)
            for sort_order, (name, kind, parent_name, zone_code, lga_name) in enumerate(entries):
                lga = None
                if lga_name:
                    lga = DeliveryLocation.objects.filter(
                        state=state, lga=lga_name
                    ).first()
                if lga is None:
                    lga_name = resolve_city_lga(state, name, index)
                    if lga_name:
                        lga = DeliveryLocation.objects.filter(
                            state=state, lga=lga_name
                        ).first()

                row, created = MajorCity.objects.get_or_create(
                    state=state, city=name,
                    defaults={
                        'zone': zones.get(zone_code),
                        'sort_order': sort_order,
                    },
                )
                if created:
                    stats['cities_created'] += 1
                else:
                    stats['cities_existing'] += 1

                if 'kind' in city_fields and row.kind != kind:
                    row.kind = kind
                    row.save(update_fields=['kind'])

                # Backfill links on rows seeded before the fields existed, but
                # never overwrite something the owner has set by hand.
                if lga is not None and 'lga' in city_fields and row.lga_id is None:
                    row.lga = lga
                    row.save(update_fields=['lga'])

    if MajorCity is not None and 'parent' in {
        f.name for f in MajorCity._meta.get_fields()
    }:
        # Second pass: parents can only be linked once every city row exists.
        for state, entries in PLACES.items():
            by_name = {
                r.city: r for r in MajorCity.objects.filter(state=state)
            }
            for name, kind, parent_name, zone_code, lga_name in entries:
                if not parent_name:
                    continue
                child = by_name.get(name)
                parent = by_name.get(parent_name)
                if child is None or parent is None:
                    continue
                if child.parent_id != parent.id:
                    child.parent = parent
                    child.save(update_fields=['parent'])

        # Prune places that came from an earlier version of the built-in list
        # and are no longer in it. Anything the owner added by hand is kept.
        if 'is_default' in city_fields:
            current = {
                (state, name)
                for state, entries in PLACES.items()
                for name, _k, _p, _z, _l in entries
            }
            stale = [
                row for row in MajorCity.objects.filter(is_default=True)
                if (row.state, row.city) not in current
            ]
            for row in stale:
                row.delete()
            stats['cities_removed'] = len(stale)

    return stats
