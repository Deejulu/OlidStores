import os, sys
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
from stores.models import Store

User = get_user_model()

# Ensure security questions
for i, text in enumerate(['First pet?', 'First school?', "Mother's maiden name?"]):
    SecurityQuestion.objects.get_or_create(
        question_key=f'q{i+1}', defaults={'question_text': text}
    )
sqs = list(SecurityQuestion.objects.all().order_by('question_key')[:3])
print("Security question IDs:", [s.id for s in sqs])

client = Client()

# Get form to see what the state/LGA choices are
r = client.get('/accounts/signup/')
print(f"Signup page: {r.status_code}")

# Try POST with form
form_data = {
    'first_name': 'Signup',
    'last_name': 'Test',
    'email': 'signup@test.com',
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
    'security_question_1': str(sqs[0].id) if len(sqs) > 0 else '',
    'security_answer_1': 'testanswer',
    'security_question_2': str(sqs[1].id) if len(sqs) > 1 else '',
    'security_answer_2': 'testanswer',
    'security_question_3': str(sqs[2].id) if len(sqs) > 2 else '',
    'security_answer_3': 'testanswer',
}

r = client.post('/accounts/signup/', form_data, follow=False)
print(f"\nSignup POST response: {r.status_code}")
if r.status_code == 302:
    print(f"Redirect to: {r.headers.get('Location', 'unknown')}")
    # Check if user/store was created
    try:
        user = User.objects.get(username='signup_test_2')
        print(f"PASS: User created")
    except:
        users = User.objects.filter(first_name='Signup')
        print(f"Users with first_name Signup: {[(u.username, u.id) for u in users]}")
else:
    # Check for form errors in the response
    html = r.content.decode()
    if 'error' in html.lower():
        # Find error messages
        import re
        errors = re.findall(r'error[^<]*', html.lower())[:5]
        print("Error snippets:", errors[:5])
    # Try to get the form from context
    if r.context and 'form' in r.context:
        form = r.context['form']
        if form.errors:
            print("Form errors:", form.errors)
        else:
            print("Form is valid but POST failed for another reason")
    else:
        print("No form in context, status was", r.status_code)
        # Check if it's a redirect to credentials_download
        loc = r.headers.get('Location', '')
        print(f"Redirect location: {loc}")
