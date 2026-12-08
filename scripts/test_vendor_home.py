import os, sys
os.chdir(r'C:\Users\user\Documents\web proj/E-Stores')
sys.path.insert(0, r'C:\Users\user\Documents\web proj/E-Stores')
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'e_stores.settings')
import django
django.setup()
from django.test import Client
from django.contrib.auth import get_user_model
User = get_user_model()
u = User.objects.get(username='localadmin')
c = Client()
c.force_login(u)
resp = c.get('/vendor/')
print('status:', resp.status_code)
html = resp.content.decode('utf-8', 'replace')
if 'My Dashboard' in html:
    print('This is vendor home')
    for term in ['Products', 'Orders', 'Analytics', 'Payments', 'Customers', 'Chat', 'Feedback']:
        idx = html.find(term)
        print('  %s: %s at %s' % (term, 'found' if idx >= 0 else 'not found', idx))
else:
    print('Not vendor home')
    # print title
    import re
    m = re.search(r'<title>(.*?)</title>', html)
    print('title:', m.group(1) if m else 'unknown')
