from django.db import migrations

def set_ojota_delta_location(apps, schema_editor):
    Store = apps.get_model('stores', 'Store')
    StoreDeliverySettings = apps.get_model('delivery', 'StoreDeliverySettings')
    store = Store.objects.filter(slug='sample-ojota-naturals').first()
    if not store:
        store = Store.objects.filter(name__icontains='Ojota Herbal').first()
    if not store:
        return
    ds, _ = StoreDeliverySettings.objects.get_or_create(store=store)
    ds.base_state = 'Delta'
    ds.base_lga = 'Uvwie'
    ds.base_city = 'Effurun'
    ds.save()

def reverse_set(apps, schema_editor):
    pass

class Migration(migrations.Migration):
    dependencies = [
        ('stores', '0025_fix_sample_vendor_locations_geo'),
        ('delivery', '0022_seed_yaba_in_lagos_mainland'),
    ]
    operations = [
        migrations.RunPython(set_ojota_delta_location, reverse_set),
    ]