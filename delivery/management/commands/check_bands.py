from django.core.management.base import BaseCommand
from delivery.models import StoreDeliverySettings, StoreLocationBand
from stores.models import Store


class Command(BaseCommand):
    help = 'Ensure every active store has delivery location bands populated.'

    def handle(self, *args, **options):
        before = StoreLocationBand.objects.count()
        self.stdout.write(f"BEFORE: {before}")
        for st in Store.objects.filter(status='active').order_by('id'):
            StoreDeliverySettings.for_store(st)
            lb = StoreLocationBand.objects.filter(store=st).count()
            self.stdout.write(f"  for_store({st.name}): loc_bands={lb}")
        self.stdout.write(f"AFTER: {StoreLocationBand.objects.count()}")