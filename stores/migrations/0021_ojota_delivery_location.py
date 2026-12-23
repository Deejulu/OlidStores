from django.db import migrations

def update_ojota_delivery(apps, schema_editor):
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
    ds.base_lga = 'Kosofe'
    ds.base_city = 'Ojota'
    ds.save()

    for state_name in ['Ogun']:
        StoreDeliveryState.objects.update_or_create(
            store=store,
            name=state_name,
            defaults={'is_active': True},
        )

def reverse_update(apps, schema_editor):
    pass

class Migration(migrations.Migration):
    dependencies = [
        ('stores', '0020_store_onboarding_tour_completed'),
        ('delivery', '0019_hide_bulk_town_cities'),
    ]
    operations = [
        migrations.RunPython(update_ojota_delivery, reverse_update),
    ]