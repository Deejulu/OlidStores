from django.db import migrations

def fix_ojota_base_location(apps, schema_editor):
    Store = apps.get_model('stores', 'Store')
    StoreDeliverySettings = apps.get_model('delivery', 'StoreDeliverySettings')
    StoreDeliveryState = apps.get_model('delivery', 'StoreDeliveryState')

    store = Store.objects.filter(slug='sample-ojota-naturals').first()
    if not store:
        store = Store.objects.filter(name__icontains='Ojota Herbal').first()
    if not store:
        return

    ds, _ = StoreDeliverySettings.objects.get_or_create(store=store)
    ds.base_state = 'Lagos'
    ds.base_lga = 'Somolu'
    ds.base_city = 'Yaba'
    ds.save()

    for state_name in ['Ogun', 'Delta']:
        StoreDeliveryState.objects.update_or_create(
            store=store,
            name=state_name,
            defaults={'is_active': True},
        )

def reverse_fix(apps, schema_editor):
    pass

class Migration(migrations.Migration):
    dependencies = [
        ('stores', '0021_ojota_delivery_location'),
        ('delivery', '0021_seed_yaba_in_somolu'),
    ]
    operations = [
        migrations.RunPython(fix_ojota_base_location, reverse_fix),
    ]