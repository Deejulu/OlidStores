from django.core.management.base import BaseCommand
from stores.models import Store
from delivery.models import (
    StoreLocationBand, StoreDeliveryBand, StoreDeliverySettings,
    StoreDeliveryState,
)
from orders.models import Cart, Order


class Command(BaseCommand):
    help = 'Remove shops left behind by debugging probes, in dependency order.'

    JUNK_SLUGS = ['fresh', 'fresh-probe', 'warri-shop', 'fresh-shop']

    def handle(self, *a, **o):
        junk = list(Store.objects.filter(slug__in=self.JUNK_SLUGS))
        if not junk:
            self.stdout.write('no probe shops left behind')
            return
        for store in junk:
            store_id = store.pk
            # Order matters: the location/band rows PROTECT the bands and the
            # settings, and orders/carts point at the store.
            StoreLocationBand.objects.filter(store_id=store_id).delete()
            StoreDeliveryState.objects.filter(store_id=store_id).delete()
            StoreDeliveryBand.objects.filter(store_id=store_id).delete()
            StoreDeliverySettings.objects.filter(store_id=store_id).delete()
            Cart.objects.filter(store_id=store_id).delete()
            Order.objects.filter(store_id=store_id).delete()
            store.delete()
            self.stdout.write(f'removed probe shop {store.slug}')
        self.stdout.write(f'total removed: {len(junk)}')
