from django.db import migrations

def seed_yaba_in_lagos_mainland(apps, schema_editor):
    DeliveryLocation = apps.get_model('delivery', 'DeliveryLocation')
    MajorCity = apps.get_model('delivery', 'MajorCity')
    Town = apps.get_model('delivery', 'Town')

    loc = DeliveryLocation.objects.filter(state__iexact='Lagos', lga__iexact='Lagos Mainland').first()
    if not loc:
        return
    city, _ = MajorCity.objects.get_or_create(
        state='Lagos', city='Lagos Mainland',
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
        ('stores', '0023_align_sample_vendor_locations'),
        ('delivery', '0021_seed_yaba_in_somolu'),
    ]
    operations = [
        migrations.RunPython(seed_yaba_in_lagos_mainland, reverse_seed),
    ]