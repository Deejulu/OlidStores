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

        # Preload locations/cities/towns to avoid per-row queries (critical on
        # Render where DB round trips are slow and startup seeding would stall).
        locations = {
            ((loc.state or "").lower(), (loc.lga or "").lower()): loc
            for loc in DeliveryLocation.objects.all()
        }
        cities = {
            ((c.state or ""), (c.city or "")): c
            for c in MajorCity.objects.all()
        }
        existing_town_keys = set(
            (lga_id, (name or "").lower())
            for lga_id, name in Town.objects.values_list("lga_id", "name")
        )

        created_cities = 0
        created_towns = 0
        updated_towns = 0
        skipped = 0
        to_create = []
        batch_size = 1000

        with data_path.open("r", encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle, delimiter="\t"):
                location = locations.get(((row.get("state") or "").lower(), (row.get("lga") or "").lower()))
                if location is None:
                    skipped += 1
                    continue

                city_key = (row["state"], row["lga"])
                city = cities.get(city_key)
                if city is None:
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
                    cities[city_key] = city
                    created_cities += int(city_created)
                if city.source_url == "https://download.geonames.org/export/dump/NG.zip" and city.is_reviewed:
                    city.is_reviewed = False
                    city.save(update_fields=["is_reviewed"])

                town_key = (location.id, (row.get("town") or "").lower())
                if town_key in existing_town_keys:
                    continue

                to_create.append(Town(
                    city=city,
                    name=row["town"],
                    kind="town",
                    lga=location,
                    latitude=row.get("latitude") or None,
                    longitude=row.get("longitude") or None,
                    source_url=(
                        f"https://www.geonames.org/{row['geonameid']}/"
                        if row.get("geonameid")
                        else "https://download.geonames.org/export/dump/NG.zip"
                    ),
                    confidence=row.get("confidence") or "likely",
                    is_reviewed=True,
                    is_active=True,
                    needs_decision=False,
                ))
                existing_town_keys.add(town_key)
                created_towns += 1

                if len(to_create) >= batch_size:
                    Town.objects.bulk_create(to_create, batch_size=batch_size, ignore_conflicts=True)
                    to_create.clear()

        if to_create:
            Town.objects.bulk_create(to_create, batch_size=batch_size, ignore_conflicts=True)

        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded Nigeria towns: {created_cities} cities, "
                f"{created_towns} towns created, {updated_towns} updated, "
                f"{skipped} skipped."
            )
        )
