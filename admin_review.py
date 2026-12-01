import os, re
os.environ['DJANGO_SETTINGS_MODULE'] = 'e_stores.settings'
import django
django.setup()
from django.test import Client
from users.models import CustomUser

c = Client()
admin = CustomUser.objects.get(username='localadmin')
c.force_login(admin)

# Test admin dashboard
resp = c.get('/admin-dashboard/')
print(f'Admin dashboard: {resp.status_code}')

# Check what links are in the dashboard
content = resp.content.decode('utf-8')
urls = re.findall(r'href="(/[^"]+)"', content)
admin_urls = [u for u in urls if any(k in u for k in ['admin', 'vendor', 'dashboard', 'orders', 'products', 'customers', 'content', 'feedback', 'notification'])]
for url in sorted(set(admin_urls)):
    print(f'  {url}')

# Test key admin pages
pages = [
    '/admin-dashboard/',
    '/admin-dashboard/orders/',
    '/admin-dashboard/products/',
    '/admin-dashboard/categories/',
    '/admin-dashboard/customers/',
    '/admin-dashboard/analytics/',
    '/admin-dashboard/content/',
    '/admin-dashboard/feedback/',
    '/admin-dashboard/chat/',
    '/admin-dashboard/management/',
    '/admin-dashboard/payments/',
    '/admin-dashboard/inventory/',
]
print('\n--- Admin Page Status Codes ---')
for page in pages:
    resp = c.get(page)
    print(f'  {page}: {resp.status_code}')

# Test admin product create
resp = c.get('/admin-dashboard/products/add/')
print(f'\nProduct create: {resp.status_code}')

# Test admin category create
resp = c.get('/admin-dashboard/categories/add/')
print(f'Category create: {resp.status_code}')
