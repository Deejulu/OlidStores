from django.core.management.base import BaseCommand

from delivery.models import (
    DeliveryLocation,
    MajorCity,
    Town,
)


class Command(BaseCommand):
    help = (
        'Seed a state\'s curated cities and towns from data_<state>.py, '
        'refusing any entry whose LGA is not in the seeded LGA table.'
    )

    def add_arguments(self, parser):
        parser.add_argument('--state', default='Delta')
        parser.add_argument('--review', action='store_true',
                            help='Mark the seeded list reviewed, making it live.')

    def handle(self, *args, **options):
        state = options['state']
        import importlib
        data = importlib.import_module(f'delivery.data_{state.lower()}')

        made_cities = made_towns = skipped = 0
        for name, lga_ref, source, order in data.CITIES:
            # A city is not given an LGA: it can span several, and the LGA
            # lives on the town. update_or_create rather than get_or_create so
            # a row that already exists from the built-in list still receives
            # its source and confidence, instead of quietly staying unsourced.
            city, created = MajorCity.objects.update_or_create(
                state=state, city=name,
                defaults={
                    'kind': MajorCity.KIND_CITY,
                    'sort_order': order,
                    'source_url': source,
                    'confidence': 'verified',
                    'lga': None,
                },
            )
            made_cities += 1 if created else 0

            for tname, kind, lga_name, tsource, torder in data.TOWNS.get(name, []):
                loc = DeliveryLocation.objects.filter(
                    state=state, lga__iexact=lga_name
                ).first()
                if loc is None:
                    # The rule the whole seeding turns on: a town whose LGA is
                    # not in the seeded table has no distance and no price, so
                    # it is refused rather than saved unpriced.
                    self.stdout.write(self.style.WARNING(
                        f'  SKIP town {tname}: LGA "{lga_name}" not in the '
                        f'seeded table for {state}.'
                    ))
                    skipped += 1
                    continue

                city = MajorCity.objects.get(state=state, city=name)
                coords = data.COORDS.get(tname)
                # Curated data wins when the broad gazetteer repeats the
                # same town under an adjoining LGA. Remove those stale copies
                # so a town has one authoritative LGA for pricing.
                Town.objects.filter(
                    city__state=state,
                    name__iexact=tname,
                ).exclude(lga=loc).delete()
                existing_town = Town.objects.filter(
                    lga=loc, name__iexact=tname
                ).first()
                if existing_town is not None:
                    existing_town.city = city
                    existing_town.kind = kind
                    existing_town.lga = loc
                    existing_town.sort_order = torder
                    existing_town.source_url = tsource
                    existing_town.confidence = 'verified'
                    existing_town.latitude = coords[0] if coords else None
                    existing_town.longitude = coords[1] if coords else None
                    existing_town.save()
                    created = False
                else:
                    _, created = Town.objects.get_or_create(
                        city=city, name=tname,
                        defaults={
                            'kind': kind,
                            'lga': loc,
                            'sort_order': torder,
                            'source_url': tsource,
                            'confidence': 'verified',
                            'latitude': coords[0] if coords else None,
                            'longitude': coords[1] if coords else None,
                        },
                    )
                made_towns += 1 if created else 0

        if options['review']:
            n = Town.objects.filter(city__state=state).update(is_reviewed=True)
            m = MajorCity.objects.filter(state=state).update(is_reviewed=True)
            self.stdout.write(self.style.SUCCESS(
                f'  Reviewed {m} cities and {n} towns in {state} - now live.'
            ))

        self.stdout.write(self.style.SUCCESS(
            f'{state}: {made_cities} cities created, {made_towns} towns '
            f'created, {skipped} town rows refused.'
        ))
        self.stdout.write(
            'Needs decision (recorded, never shown): '
            f'{len(getattr(data, "NEEDS_DECISION", []))}'
        )
