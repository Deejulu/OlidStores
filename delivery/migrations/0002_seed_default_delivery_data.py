"""
Seed the default delivery pricing data.

Runs automatically on `migrate`, so a fresh install and every deploy get the
zones, size multipliers, base price and all 774 State/LGA mappings without
anyone having to remember a management command.
"""
from decimal import Decimal

from django.db import migrations

from delivery.defaults import seed_all


def forwards(apps, schema_editor):
    DeliveryZone = apps.get_model('delivery', 'DeliveryZone')
    DeliverySizeRule = apps.get_model('delivery', 'DeliverySizeRule')
    DeliveryPricingSettings = apps.get_model('delivery', 'DeliveryPricingSettings')
    DeliveryLocation = apps.get_model('delivery', 'DeliveryLocation')

    seed_all(
        DeliveryZone, DeliverySizeRule, DeliveryPricingSettings, DeliveryLocation,
        force=False, base_price=Decimal('3000.00'),
    )


def backwards(apps, schema_editor):
    # Removing the seeded pricing data would silently break checkout, so this
    # migration is intentionally irreversible.
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('delivery', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
