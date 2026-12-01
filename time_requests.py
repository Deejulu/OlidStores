import os
import django
import time
import requests

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'e_stores.settings')
django.setup()

from django.test import Client
from stores.models import Store, StoreMembership
from django.contrib.auth import get_user_model

User = get_user_model()
store = Store.objects.get(slug='german-clothing')
m = StoreMembership.objects.filter(store=store, user__is_superuser=False).first()
c = Client()
user = m.user if m else User.objects.filter(is_superuser=True).first()
c.force_login(user)
COOKIE = c.cookies['sessionid'].value

for url in ['/', '/shop/', '/vendor/', '/vendor/preview/']:
    start = time.time()
    try:
        r = requests.get(f'http://127.0.0.1:8000{url}', 
                         cookies={'sessionid': COOKIE},
                         timeout=30)
        elapsed = time.time() - start
        print(f'{url}: {r.status_code} in {elapsed:.2f}s, {len(r.content)} bytes')
    except Exception as e:
        elapsed = time.time() - start
        print(f'{url}: FAILED after {elapsed:.2f}s - {e}')
