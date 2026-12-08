from django.db import migrations
from django.db.models import Count


def clean_bulk_town_cities(apps, schema_editor):
    MajorCity = apps.get_model("delivery", "MajorCity")
    Town = apps.get_model("delivery", "Town")

    MajorCity.objects.filter(
        is_default=False,
        source_url="https://download.geonames.org/export/dump/NG.zip",
    ).update(is_reviewed=False)

    duplicate_groups = (
        Town.objects.values("lga_id", "name")
        .annotate(total=Count("id"))
        .filter(total__gt=1)
    )

    for group in duplicate_groups.iterator():
        rows = Town.objects.filter(
            lga_id=group["lga_id"],
            name=group["name"],
        ).select_related("city")

        keep = rows.filter(city__is_reviewed=True).first() or rows.first()
        if keep is not None:
            rows.exclude(pk=keep.pk).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("delivery", "0018_seed_nigeria_towns"),
    ]

    operations = [
        migrations.RunPython(clean_bulk_town_cities, migrations.RunPython.noop),
    ]
