"""
Re-seed cities after adding kind/parent and expanding the list.

Adds the new places, categorises every place, and links each district/area to
the city it sits inside. Existing zones set by hand are untouched.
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
        ('delivery', '0008_majorcity_kind_majorcity_parent_alter_majorcity_zone'),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
