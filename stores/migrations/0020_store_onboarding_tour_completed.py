# Generated migration (made idempotent for Render deploy safety; PostgreSQL & SQLite)

from django.db import migrations, models


def _build_field():
    field = models.BooleanField(
        default=False,
        help_text='Whether the vendor has completed the compulsory shop setup tour.',
    )
    field.set_attributes_from_name('onboarding_tour_completed')
    return field


def _add_onboarding_tour_completed(apps, schema_editor):
    table = 'stores_store'
    with schema_editor.connection.cursor() as cursor:
        cols = {
            c.name
            for c in schema_editor.connection.introspection.get_table_description(cursor, table)
        }
    if 'onboarding_tour_completed' in cols:
        return
    Store = apps.get_model('stores', 'Store')
    schema_editor.add_field(Store, _build_field())


def _remove_onboarding_tour_completed(apps, schema_editor):
    table = 'stores_store'
    with schema_editor.connection.cursor() as cursor:
        cols = {
            c.name
            for c in schema_editor.connection.introspection.get_table_description(cursor, table)
        }
    if 'onboarding_tour_completed' not in cols:
        return
    Store = apps.get_model('stores', 'Store')
    schema_editor.remove_field(Store, _build_field())


class Migration(migrations.Migration):

    dependencies = [
        ('stores', '0019_store_commission_override'),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.RunPython(_add_onboarding_tour_completed, _remove_onboarding_tour_completed),
            ],
            state_operations=[
                migrations.AddField(
                    model_name='store',
                    name='onboarding_tour_completed',
                    field=models.BooleanField(
                        default=False,
                        help_text='Whether the vendor has completed the compulsory shop setup tour.',
                    ),
                ),
            ],
        ),
    ]
