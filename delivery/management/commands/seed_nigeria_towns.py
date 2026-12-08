import csv
from pathlib import Path

from django.core.management.base import BaseCommand

from delivery.models import DeliveryLocation, MajorCity, Town


class Command(BaseCommand):
    help = "Seed the reviewed Nigeria state/LGA/town catalog from bundled source data."

    def handle(self, *args, **options):
        data_path = Path(__file__).resolve().parents[2] / "data" / "nigeria_towns.tsv"
        if not data_path.exists():
            self.stderr.write(self.style.ERROR("nigeria_towns.tsv was not found."))
            return

        created_cities = 0
        created_towns = 0
        updated_towns = 0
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
                if city.source_url == "https://download.geonames.org/export/dump/NG.zip":
                    if city.is_reviewed:
                        city.is_reviewed = False
                        city.save(update_fields=["is_reviewed"])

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
                if not town_created:
                    updated_towns += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded Nigeria towns: {created_cities} cities, "
                f"{created_towns} towns created, {updated_towns} updated, "
                f"{skipped} skipped."
            )
        )
