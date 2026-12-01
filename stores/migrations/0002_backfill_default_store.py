from django.db import migrations

DEFAULT_STORE_SLUG = 'olid-stores'
DEFAULT_STORE_NAME = 'Olid Stores'

BACKFILL_TARGETS = (
    ('products', 'Category'),
    ('products', 'Product'),
    ('orders', 'Order'),
    ('orders', 'PaymentTransaction'),
    ('core', 'ChatConversation'),
    ('users', 'Activity'),
)


def _default_store_pk(apps, schema_editor):
    Store = apps.get_model('stores', 'Store')
    StoreMembership = apps.get_model('stores', 'StoreMembership')
    User = apps.get_model('users', 'CustomUser')
    db = schema_editor.connection.alias

    store = Store.objects.using(db).filter(slug=DEFAULT_STORE_SLUG).first()
    if store is not None:
        return store.pk

    owner = User.objects.using(db).filter(is_superuser=True).order_by('pk').first()
    if owner is None:
        owner = User.objects.using(db).exclude(is_superuser=True).order_by('pk').first()
    if owner is None:
        # Nothing to own the platform store. Leave store_id NULL and let the
        # NOT NULL step fail loudly rather than silently attributing the
        # catalogue to a made-up user.
        return None

    store = Store.objects.using(db).create(
        name=DEFAULT_STORE_NAME,
        slug=DEFAULT_STORE_SLUG,
        owner_id=owner.pk,
        status='active',
        is_listed_in_directory=True,
    )
    StoreMembership.objects.using(db).create(
        store_id=store.pk,
        user_id=owner.pk,
        role='owner',
    )
    return store.pk


def backfill_default_store(apps, schema_editor):
    db = schema_editor.connection.alias
    store_pk = _default_store_pk(apps, schema_editor)
    if store_pk is None:
        return

    for app_label, model_name in BACKFILL_TARGETS:
        model = apps.get_model(app_label, model_name)
        model.objects.using(db).filter(store_id__isnull=True).update(store_id=store_pk)


def clear_backfill(apps, schema_editor):
    db = schema_editor.connection.alias
    Store = apps.get_model('stores', 'Store')
    store_pk = Store.objects.using(db).filter(slug=DEFAULT_STORE_SLUG).values_list('pk', flat=True).first()
    if store_pk is None:
        return
    for app_label, model_name in BACKFILL_TARGETS:
        model = apps.get_model(app_label, model_name)
        model.objects.using(db).filter(store_id=store_pk).update(store_id=None)


class Migration(migrations.Migration):

    dependencies = [
        ('stores', '0001_initial'),
        ('products', '0012_category_store_product_store_alter_category_name_and_more'),
        ('orders', '0028_order_store_paymenttransaction_store'),
        ('core', '0034_chatconversation_store'),
        ('users', '0021_activity_store'),
    ]

    operations = [
        migrations.RunPython(backfill_default_store, clear_backfill),
    ]
