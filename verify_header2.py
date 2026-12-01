import os
import django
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

r = requests.get('http://127.0.0.1:8000/vendor/preview/', 
                 cookies={'sessionid': COOKIE},
                 timeout=10)
print('Status:', r.status_code)
print('Has header:', b'<header class="main-header">' in r.content)
print('Length:', len(r.content))
