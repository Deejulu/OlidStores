import csv
from pathlib import Path

from django.db import migrations


def seed_nigeria_towns(apps, schema_editor):
    DeliveryLocation = apps.get_model("delivery", "DeliveryLocation")
    MajorCity = apps.get_model("delivery", "MajorCity")
    Town = apps.get_model("delivery", "Town")

    data_path = Path(__file__).resolve().parents[1] / "data" / "nigeria_towns.tsv"
    if not data_path.exists():
        return

    created_cities = 0
    created_towns = 0
    skipped = 0

    with data_path.open("r", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle, delimiter="\t"):
            location = DeliveryLocation.objects.filter(
                state__iexact=row["state"],
                lga__iexact=row["lga"],
            ).first()
            if location is None:
                skipped += 1
                continue

            city, city_created = MajorCity.objects.get_or_create(
                state=row["state"],
                city=row["lga"],
                defaults={
                    "kind": "area",
                    "lga": location,
                    "source_url": "https://download.geonames.org/export/dump/NG.zip",
                    "confidence": "likely",
                    "is_default": False,
                    "is_reviewed": False,
                },
            )
            created_cities += int(city_created)

            if Town.objects.filter(lga=location, name=row["town"]).exists():
                continue

            town, town_created = Town.objects.update_or_create(
                city=city,
                name=row["town"],
                defaults={
                    "kind": "town",
                    "lga": location,
                    "latitude": row["latitude"] or None,
                    "longitude": row["longitude"] or None,
                    "source_url": (
                        f"https://www.geonames.org/{row['geonameid']}/"
                        if row["geonameid"]
                        else "https://download.geonames.org/export/dump/NG.zip"
                    ),
                    "confidence": row["confidence"],
                    "is_reviewed": True,
                    "is_active": True,
                    "needs_decision": False,
                },
            )
            created_towns += int(town_created)


class Migration(migrations.Migration):
    dependencies = [
        ("delivery", "0017_clear_store_town_delivery"),
    ]

    operations = [
        migrations.RunPython(seed_nigeria_towns, migrations.RunPython.noop),
    ]
