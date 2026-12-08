from django.db import migrations


def clear_store_town_delivery(apps, schema_editor):
    StoreTownDelivery = apps.get_model('delivery', 'StoreTownDelivery')
    StoreTownDelivery.objects.all().delete()


class Migration(migrations.Migration):
    dependencies = [
        ('delivery', '0016_storetowndelivery'),
    ]

    operations = [
        migrations.RunPython(clear_store_town_delivery, migrations.RunPython.noop),
    ]
