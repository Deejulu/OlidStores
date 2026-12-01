"""
Seed the curated major-city list.

Runs on `migrate`, so a fresh install and every deploy gets the default list of
well-known cities per state without a manual step. Existing cities are left
alone, so anything David has added, renamed or re-zoned in the admin survives.
"""
from decimal import Decimal

from django.db import migrations

from delivery.defaults import seed_all


def forwards(apps, schema_editor):
    seed_all(
        apps.get_model('delivery', 'DeliveryZone'),
        apps.get_model('delivery', 'DeliverySizeRule'),
        apps.get_model('delivery', 'DeliveryPricingSettings'),
        apps.get_model('delivery', 'DeliveryLocation'),
        MajorCity=apps.get_model('delivery', 'MajorCity'),
        DeliveryState=apps.get_model('delivery', 'DeliveryState'),
        force=False,
        base_price=Decimal('3000.00'),
    )


def backwards(apps, schema_editor):
    # Removing the seeded city list would silently break city-based checkout,
    # so this migration is intentionally irreversible.
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('delivery', '0006_deliverystate_deliverylocation_distance_km_and_more'),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
