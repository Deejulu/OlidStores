import os
import sys
import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'e_stores.settings')
sys.path.insert(0, r'C:\Users\user\Documents\web proj\E-Stores')
django.setup()

from django.test import Client

c = Client()
resp = c.get('/vendor/preview/')
print('Status:', resp.status_code)
print('Content length:', len(resp.content))
print('Header present:', b'<header' in resp.content)
print('Main header class:', b'class="main-header"' in resp.content)
print('First 500 chars:')
print(resp.content[:500])
