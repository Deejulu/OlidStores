import os, django
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'e_stores.settings')
django.setup()

from delivery.models import DeliveryLocation, DeliveryState, StoreLocationBand
from stores.utils import get_default_store

store = get_default_store()
print(f"{'State':25} {'loc_rows':>9} {'active':>7} {'banded':>7} {'reason'}")
for s in DeliveryState.objects.all().order_by('name'):
    locs = DeliveryLocation.objects.filter(state__iexact=s.name)
    total = locs.count()
    active = locs.filter(is_active=True).count()
    banded = StoreLocationBand.objects.filter(
        store=store, location__state__iexact=s.name,
        location__is_active=True, band__is_available=True).count()
    if banded == 0:
        if total == 0:
            reason = 'NO DeliveryLocation rows in DB'
        elif active == 0:
            reason = 'all locations inactive'
        else:
            reason = 'no band rows / bands unavailable'
    else:
        reason = ''
    print(f"{s.name:25} {total:>9} {active:>7} {banded:>7}  {reason}")
print()
print('Total DeliveryLocation rows:', DeliveryLocation.objects.count())
print('Distinct states in DeliveryLocation:', DeliveryLocation.objects.values('state').distinct().count())
