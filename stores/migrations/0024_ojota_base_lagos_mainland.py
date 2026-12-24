from django.db import migrations

def fix_ojota_base_to_lagos_mainland(apps, schema_editor):
    Store = apps.get_model('stores', 'Store')
    StoreDeliverySettings = apps.get_model('delivery', 'StoreDeliverySettings')

    store = Store.objects.filter(slug='sample-ojota-naturals').first()
    if not store:
        store = Store.objects.filter(name__icontains='Ojota Herbal').first()
    if not store:
        return

    ds, _ = StoreDeliverySettings.objects.get_or_create(store=store)
    ds.base_state = 'Lagos'
    ds.base_lga = 'Lagos Mainland'
    ds.base_city = 'Yaba'
    ds.save()

def reverse_fix(apps, schema_editor):
    pass

class Migration(migrations.Migration):
    dependencies = [
        ('stores', '0023_align_sample_vendor_locations'),
        ('delivery', '0022_seed_yaba_in_lagos_mainland'),
    ]
    operations = [
        migrations.RunPython(fix_ojota_base_to_lagos_mainland, reverse_fix),
    ]