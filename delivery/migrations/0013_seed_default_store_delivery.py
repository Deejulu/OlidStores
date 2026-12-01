"""Seed the default shop's per-store delivery config from the platform singleton.

Before this the platform had one base location, one set of zones and one
active-state list. Those numbers are copied onto the default shop's
StoreDeliverySettings, StoreDeliveryBand, StoreLocationBand and
StoreDeliveryState rows so that, with VENDOR_MODE off, checkout prices
identically to before. Nothing is invented: a shop with no rows falls back to
the singleton, so a fresh deployment with no shops still works.
"""
from decimal import Decimal

from django.db import migrations

DEFAULT_STORE_SLUG = 'olid-stores'


def seed_default_store_delivery(apps, schema_editor):
    Store = apps.get_model('stores', 'Store')
    Settings = apps.get_model('delivery', 'StoreDeliverySettings')
    Band = apps.get_model('delivery', 'StoreDeliveryBand')
    LocationBand = apps.get_model('delivery', 'StoreLocationBand')
    State = apps.get_model('delivery', 'StoreDeliveryState')
    LegacySettings = apps.get_model('delivery', 'DeliveryPricingSettings')
    LegacyZone = apps.get_model('delivery', 'DeliveryZone')
    LegacyState = apps.get_model('delivery', 'DeliveryState')
    Location = apps.get_model('delivery', 'DeliveryLocation')
    db = schema_editor.connection.alias

    store = Store.objects.using(db).filter(slug=DEFAULT_STORE_SLUG).first()
    if store is None:
        return

    legacy = LegacySettings.objects.using(db).filter(pk=1).first()

    settings_kwargs = {
        'base_state': legacy.base_state if legacy else '',
        'base_lga': legacy.base_lga if legacy else '',
        'base_city': legacy.base_city if legacy else '',
        'base_latitude': legacy.base_latitude if legacy else None,
        'base_longitude': legacy.base_longitude if legacy else None,
        'auto_assign_bands': legacy.auto_assign_zones if legacy else True,
    }
    if legacy is not None:
        settings_kwargs['base_price'] = legacy.base_price
        settings_kwargs['rounding_step'] = legacy.rounding_step
    Settings.objects.using(db).update_or_create(
        store=store, defaults=settings_kwargs,
    )

    # One band per legacy zone, keeping order and edges so distances land in
    # the same band they did before.
    zone_to_band = {}
    for zone in LegacyZone.objects.using(db).order_by('sort_order', 'id'):
        band, _ = Band.objects.using(db).update_or_create(
            store=store,
            name=zone.name,
            defaults={
                'multiplier': zone.multiplier,
                'max_km': zone.max_km,
                'is_available': zone.is_available,
                'sort_order': zone.sort_order,
            },
        )
        zone_to_band[zone.pk] = band.pk

    # Existing destinations keep whatever band they were on, and crucially keep
    # the manual flag, so an owner's hand-picked band is not overwritten.
    for location in Location.objects.using(db).exclude(zone_id=None):
        band_pk = zone_to_band.get(location.zone_id)
        if band_pk is None:
            continue
        LocationBand.objects.using(db).update_or_create(
            store=store,
            location_id=location.pk,
            defaults={
                'band_id': band_pk,
                'zone_source': location.zone_source,
                'distance_km': location.distance_km,
            },
        )

    for state in LegacyState.objects.using(db):
        State.objects.using(db).update_or_create(
            store=store, name=state.name, defaults={'is_active': state.is_active},
        )


def clear_default_store_delivery(apps, schema_editor):
    Store = apps.get_model('stores', 'Store')
    db = schema_editor.connection.alias
    store = Store.objects.using(db).filter(slug=DEFAULT_STORE_SLUG).first()
    if store is None:
        return
    for model in ('StoreLocationBand', 'StoreDeliveryBand', 'StoreDeliveryState'):
        apps.get_model('delivery', model).objects.using(db).filter(store=store).delete()
    apps.get_model('delivery', 'StoreDeliverySettings').objects.using(db).filter(store=store).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('delivery', '0012_storedeliveryband_storedeliverysettings_and_more'),
        ('stores', '0004_store_is_listed_in_catalog'),
    ]

    operations = [
        migrations.RunPython(seed_default_store_delivery, clear_default_store_delivery),
    ]
