import os
import django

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

# Test /shop/ (platform shop)
resp = c.get('/shop/')
print('=== /shop/ ===')
print('Status:', resp.status_code)
print('Content length:', len(resp.content))
print('Header present:', b'<header' in resp.content)
print('Main header class:', b'class="main-header"' in resp.content)

# Test /vendor/preview/ (vendor shop)
resp2 = c.get('/vendor/preview/')
print('=== /vendor/preview/ ===')
print('Status:', resp2.status_code)
print('Content length:', len(resp2.content))
print('Header present:', b'<header' in resp2.content)
print('Main header class:', b'class="main-header"' in resp2.content)
