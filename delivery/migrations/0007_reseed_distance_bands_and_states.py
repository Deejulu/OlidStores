"""
Re-seed after the distance-band, state-toggle and city-LGA link changes.

Brings an existing database up to date: adds the DeliveryState rows, the
distance band edges, coordinates on every LGA, and the city -> LGA link.
Safe to re-run; existing owner edits are preserved.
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
        base_price=None,
    )


def backwards(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('delivery', '0005_seed_major_cities'),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
