import os, sys
sys.path.insert(0, os.getcwd())
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'e_stores.settings')
import django; django.setup()

from django.contrib.auth import get_user_model
from stores.models import Store

User = get_user_model()

# Get the stores created by signup test
for user in User.objects.filter(first_name='Signup').order_by('-id'):
    stores = Store.objects.filter(owner=user)
    for store in stores:
        print(f"User: {user.username}")
        print(f"  Store: {store.name}")
        print(f"  bank_code: {store.bank_code}")
        print(f"  account_number: {store.account_number}")
        print(f"  account_holder_name: {store.account_holder_name}")
        print(f"  bank_name: {store.bank_name}")
        print(f"  vendor_email: {store.contact_email}")
        print(f"  vendor_phone: {store.contact_phone}")
        print(f"  social_links: {store.social_links}")

# Verify payout page pre-fills with signup data
from django.test import Client
import paystack.client as pm
class FPC:
    def __init__(self, **kw): pass
    def list_banks(self): return {'data': [{'code': '011', 'name': 'First Bank'}]}
pm.PaystackClient = FPC

user = User.objects.filter(first_name='Signup').order_by('-id').first()
store = Store.objects.filter(owner=user).first()

client = Client()
client.force_login(user)

r = client.get('/vendor/payout/', follow=True)
html = r.content.decode()
print(f"\nPayout page status: {r.status_code}")
print(f"Pre-filled account_holder_name: '{store.account_holder_name}' in HTML: {store.account_holder_name in html}")
print(f"Pre-filled account_number: '{store.account_number}' in HTML: {store.account_number in html}")
print(f"Pre-filled bank_code: '{store.bank_code}' in HTML: {store.bank_code in html}")
print(f"Bank name resolved: '{store.bank_name}' in HTML: {store.bank_name in html}")
