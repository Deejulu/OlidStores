import os, sys
sys.path.insert(0, os.getcwd())
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'e_stores.settings')
import django; django.setup()

# Patch Paystack with correct format
import paystack.client as pm
class FPC:
    def __init__(self, **kw): pass
    def list_banks(self):
        return [
            {'name': 'First Bank of Nigeria', 'code': '011', 'country': 'NG', 'currency': 'NGN'},
            {'name': 'Sterling Bank', 'code': '002', 'country': 'NG', 'currency': 'NGN'},
            {'name': 'Access Bank', 'code': '004', 'country': 'NG', 'currency': 'NGN'},
        ]
    def verify_account(self, **kw): return {'account_name': 'Test User'}
pm.PaystackClient = FPC

from django.contrib.auth import get_user_model
from stores.models import Store, StoreMembership
User = get_user_model()

# Clean up test data
Store.objects.filter(name='Test Shop').delete()
User.objects.filter(username__startswith='SignupTest2026').delete()
User.objects.filter(username__startswith='SignupTest2026').delete()

# Get security questions
from users.models import SecurityQuestion
sqs = list(SecurityQuestion.objects.all().order_by('question_key')[:3])
print(f"Security questions: {[(s.id, s.question_text) for s in sqs]}")

# Test signup
from django.test import Client
client = Client()

form_data = {
    'first_name': 'Signup',
    'last_name': 'Test',
    'email': 'signup_new@test.com',
    'account_type': 'vendor',
    'password1': 'TestPass123!',
    'password2': 'TestPass123!',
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
for i, sq in enumerate(sqs):
    form_data[f'security_question_{i+1}'] = str(sq.id)
    form_data[f'security_answer_{i+1}'] = 'testanswer'

r = client.post('/accounts/signup/', form_data, follow=False)
print(f"\nSignup POST: {r.status_code} -> {r.headers.get('Location', 'no redirect')}")

# Check if user and store were created correctly
user = User.objects.filter(first_name='Signup').order_by('-id').first()
if user:
    print(f"PASS: User created: {user.username}")
    store = Store.objects.filter(owner=user).first()
    if store:
        print(f"PASS: Store created: {store.name}")
        checks = {
            'bank_code': (store.bank_code, '011'),
            'account_number': (store.account_number, '0123456789'),
            'account_holder_name': (store.account_holder_name, 'Signup Test User'),
            'bank_name': (store.bank_name, 'First Bank of Nigeria'),
            'contact_email': (store.contact_email, 'shop@test.com'),
            'contact_phone': (store.contact_phone, '08012345678'),
            'vendor_email': (store.contact_email, 'shop@test.com'),
        }
        print("\nStore field verification:")
        all_ok = True
        for field, (actual, expected) in checks.items():
            ok = actual == expected
            print(f"  {'PASS' if ok else 'FAIL'}: {field} = {actual}")
            if not ok: all_ok = False
        
        # Check delivery settings
        from delivery.models import StoreDeliverySettings
        try:
            delivery = StoreDeliverySettings.objects.get(store=store)
            print(f"  {'PASS' if delivery.base_state == 'Lagos' else 'FAIL'}: base_state = {delivery.base_state}")
            print(f"  {'PASS' if delivery.base_lga == 'Lagos Island' else 'FAIL'}: base_lga = {delivery.base_lga}")
            print(f"  {'PASS' if str(delivery.base_price) == '500.00' or str(delivery.base_price) == '500' else 'FAIL'}: base_price = {delivery.base_price}")
        except Exception as e:
            print(f"  FAIL: StoreDeliverySettings: {e}")
            all_ok = False
    else:
        print("FAIL: Store not created")
        all_ok = False
else:
    print("FAIL: User not created")
    all_ok = False

print(f"\nAll checks: {'PASS' if all_ok else 'FAIL'}")
