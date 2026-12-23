from django.db import migrations

def seed_towns_for_all_lgas(apps, schema_editor):
    DeliveryLocation = apps.get_model('delivery', 'DeliveryLocation')
    MajorCity = apps.get_model('delivery', 'MajorCity')
    Town = apps.get_model('delivery', 'Town')

    for loc in DeliveryLocation.objects.all():
        city_name = loc.lga
        city, _ = MajorCity.objects.get_or_create(
            state=loc.state,
            city=city_name,
            defaults={'is_active': True, 'is_reviewed': False},
        )
        Town.objects.get_or_create(
            city=city,
            name=city_name,
            defaults={
                'lga': loc,
                'is_active': True,
                'is_reviewed': False,
                'needs_decision': False,
            },
        )

def reverse_seed(apps, schema_editor):
    pass

class Migration(migrations.Migration):
    dependencies = [
        ('stores', '0021_ojota_delivery_location'),
        ('delivery', '0019_hide_bulk_town_cities'),
    ]
    operations = [
        migrations.RunPython(seed_towns_for_all_lgas, reverse_seed),
    ]