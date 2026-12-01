"""
Re-seed the curated place list after the hierarchy + expansion changes.

Also prunes built-in places that are no longer in the list, so the dropdown
matches what the list actually contains. Nothing the owner added by hand is
removed.
"""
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
        ('delivery', '0010_majorcity_is_default'),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
