from django.core.management.base import BaseCommand
from delivery.models import StoreDeliveryState


class Command(BaseCommand):
    help = (
        'Delete per-shop delivery state rows, so the owner tick-list alone '
        'decides what checkout offers.'
    )

    def handle(self, *a, **o):
        n, _ = StoreDeliveryState.objects.all().delete()
        self.stdout.write(f'deleted {n} per-shop state rows')
