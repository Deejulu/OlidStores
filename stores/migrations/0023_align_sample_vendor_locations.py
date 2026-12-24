from django.db import migrations

def align_sample_vendor_locations(apps, schema_editor):
    Store = apps.get_model('stores', 'Store')
    StoreDeliverySettings = apps.get_model('delivery', 'StoreDeliverySettings')
    StoreDeliveryState = apps.get_model('delivery', 'StoreDeliveryState')

    try:
        from admin_dashboard.seed_vendors import VENDOR_SEEDS
    except Exception:
        VENDOR_SEEDS = []

    for seed in VENDOR_SEEDS:
        key = seed.get('key')
        slug = 'sample-{}'.format(key)
        store = Store.objects.filter(slug=slug).first()
        if not store:
            continue
        base = seed.get('base') or ()
        state_name = base[0] if len(base) > 0 else ''
        lga_name = base[1] if len(base) > 1 else ''
        city_name = base[2] if len(base) > 2 else ''
        ds, _ = StoreDeliverySettings.objects.get_or_create(store=store)
        ds.base_state = state_name
        ds.base_lga = lga_name
        ds.base_city = city_name
        ds.save()

        # Reset active delivery states to match the seed's destinations.
        StoreDeliveryState.objects.filter(store=store).update(is_active=False)
        for dest in (seed.get('destination_states') or []):
            StoreDeliveryState.objects.update_or_create(
                store=store,
                name=dest,
                defaults={'is_active': True},
            )

def reverse_align(apps, schema_editor):
    pass

class Migration(migrations.Migration):
    dependencies = [
        ('stores', '0022_fix_ojota_base_location'),
        ('delivery', '0021_seed_yaba_in_somolu'),
    ]
    operations = [
        migrations.RunPython(align_sample_vendor_locations, reverse_align),
    ]