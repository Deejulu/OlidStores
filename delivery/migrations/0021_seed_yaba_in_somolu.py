from django.db import migrations

def seed_yaba_in_somolu(apps, schema_editor):
    DeliveryLocation = apps.get_model('delivery', 'DeliveryLocation')
    MajorCity = apps.get_model('delivery', 'MajorCity')
    Town = apps.get_model('delivery', 'Town')

    loc = DeliveryLocation.objects.filter(state__iexact='Lagos', lga__iexact='Somolu').first()
    if not loc:
        return
    city, _ = MajorCity.objects.get_or_create(
        state='Lagos', city='Somolu',
        defaults={'is_active': True, 'is_reviewed': False},
    )
    Town.objects.get_or_create(
        city=city, name='Yaba',
        defaults={'lga': loc, 'is_active': True, 'is_reviewed': False, 'needs_decision': False},
    )

def reverse_seed(apps, schema_editor):
    pass

class Migration(migrations.Migration):
    dependencies = [
        ('stores', '0021_ojota_delivery_location'),
        ('delivery', '0020_seed_town_per_lga'),
    ]
    operations = [
        migrations.RunPython(seed_yaba_in_somolu, reverse_seed),
    ]