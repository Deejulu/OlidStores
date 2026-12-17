# Generated migration (made idempotent for Render deploy safety)

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('stores', '0019_store_commission_override'),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.RunSQL(
                    sql=(
                        "ALTER TABLE stores_store "
                        "ADD COLUMN IF NOT EXISTS onboarding_tour_completed boolean NOT NULL DEFAULT false;"
                    ),
                    reverse_sql=(
                        "ALTER TABLE stores_store "
                        "DROP COLUMN IF EXISTS onboarding_tour_completed;"
                    ),
                ),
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
