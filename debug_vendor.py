import os
os.environ['DJANGO_SETTINGS_MODULE'] = 'e_stores.settings'
import django
django.setup()

from django.test import Client
from users.models import CustomUser
from stores.models import Store, StoreMembership
from stores.scopes import vendor_mode_enabled, vendor_store_for
from django.conf import settings

print(f"VENDOR_MODE in settings: {getattr(settings, 'VENDOR_MODE', 'NOT SET')}")
print(f"vendor_mode_enabled() result: {vendor_mode_enabled()}")

vendor_user = None
for u in CustomUser.objects.filter(role='customer'):
    if Store.objects.filter(owner=u, status='active').exists():
        vendor_user = u
        break

if vendor_user:
    print(f"\nVendor user: {vendor_user.username}")
    store = vendor_store_for(vendor_user)
    print(f"vendor_store_for result: {store}")

    memberships = StoreMembership.objects.filter(user=vendor_user)
    print(f"Memberships: {memberships.count()}")
    for m in memberships:
        print(f"  Store: {m.store.name}, role: {m.role}")

    c = Client()
    c.force_login(vendor_user)

    resp = c.get('/vendor/')
    print(f"\n/vendor/ status: {resp.status_code}")
    content = resp.content.decode('utf-8', errors='replace')[:3000]
    print(f"Content preview:\n{content}")
