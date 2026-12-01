import os, sys, json
sys.path.insert(0, os.getcwd())
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'e_stores.settings')
import django; django.setup()

import paystack.client as pm
class FPC:
    def __init__(self, **kw): pass
    def list_banks(self): return {'data': [{'code': '011', 'name': 'First Bank'}, {'code': '002', 'name': 'Sterling'}, {'code': '004', 'name': 'Access'}]}
    def verify_account(self, **kw): return {'account_name': 'Signup Test User'}
pm.PaystackClient = FPC

from django.test import Client
from django.contrib.auth import get_user_model
from users.models import SecurityQuestion
from stores.models import Store, StoreMembership

User = get_user_model()

# Ensure security questions exist
for i, text in enumerate(['First pet?', 'First school?', "Mother's maiden name?"]):
    SecurityQuestion.objects.get_or_create(
        question_key=f'q{i+1}', defaults={'question_text': text}
    )
sqs = list(SecurityQuestion.objects.all()[:3])
print(f"Security questions: {[s.pk for s in sqs]}")

client = Client()

# Get the signup page first to get the form
r = client.get('/accounts/signup/')
print(f"Signup page: {r.status_code}")

# Count fields on the form
html = r.content.decode()
for field in ['account_type', 'vendor_shop_name', 'vendor_email', 'vendor_phone', 
              'vendor_social', 'base_state', 'base_lga', 'base_price',
              'bank_code', 'account_number', 'account_holder_name']:
    print(f"  {'PASS' if field in html else 'FAIL'}: HTML has {field}")

# Post signup as vendor
form_data = {
    'username': 'signup_test_user',
    'email': 'signup@test.com',
    'first_name': 'Signup',
    'last_name': 'Test',
    'phone': '08012345678',
    'password1': 'TestPass123!',
    'password2': 'TestPass123!',
    'account_type': 'vendor',
    'vendor_shop_name': 'Test Shop',
    'vendor_email': 'shop@test.com',
    'vendor_phone': '08012345678',
    'vendor_social': 'https://instagram.com/testshop',
    'base_state': 'Lagos',
    'base_lga': 'Lagos Island',
    'base_price': '500',
    'bank_code': '011',
    'account_number': '0123456789',
    'account_holder_name': 'Signup Test User',
}

# We need security question answers
for i, sq in enumerate(sqs):
    form_data[f'security_question_{i+1}'] = sq.pk
    form_data[f'security_answer_{i+1}'] = 'testanswer'

r = client.post('/accounts/signup/', form_data, follow=True)
print(f"\nSignup POST: {r.status_code}")
if r.status_code == 200:
    # Check if user was created
    try:
        user = User.objects.get(username='signup_test_user')
        print(f"  PASS: User created: {user.username}, role={user.role}")
        # Check if store was created
        try:
            store = Store.objects.get(name='Test Shop', owner=user)
            print(f"  PASS: Store created: {store.name}")
            print(f"    bank_code: {store.bank_code}")
            print(f"    account_number: {store.account_number}")
            print(f"    account_holder_name: {store.account_holder_name}")
            print(f"    bank_name: {store.bank_name}")
            print(f"    vendor_email: {store.vendor_email}")
            print(f"    base_price: {store.base_price}")
            print(f"    base_state: {store.base_state}")
            print(f"    base_lga: {store.base_lga}")
            # Verify all fields
            checks = {
                'bank_code': store.bank_code == '011',
                'account_number': store.account_number == '0123456789',
                'account_holder_name': store.account_holder_name == 'Signup Test User',
                'vendor_email': store.vendor_email == 'shop@test.com',
                'vendor_phone': store.vendor_phone == '08012345678',
                'vendor_social': store.vendor_social == 'https://instagram.com/testshop',
                'base_state': store.base_state == 'Lagos',
                'base_lga': store.base_lga == 'Lagos Island',
                'base_price': str(store.base_price) == '500.00' or str(store.base_price) == '500',
            }
            print("\n  Store field checks:")
            for f, ok in checks.items():
                print(f"    {'PASS' if ok else 'FAIL'}: {f} = {getattr(store, f)}")
        except Store.DoesNotExist:
            print(f"  FAIL: Store not created")
    except User.DoesNotExist:
        print(f"  FAIL: User not created")
        # Check form errors
        if 'form' in r.context:
            print(f"  Form errors: {r.context['form'].errors}")
    except Exception as e:
        print(f"  FAIL: Exception: {type(e).__name__}: {e}")
        if 'form' in r.context:
            print(f"  Form errors: {r.context['form'].errors}")
