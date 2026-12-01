import os
import sys
import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'e_stores.settings')
sys.path.insert(0, r'C:\Users\user\Documents\web proj\E-Stores')
django.setup()

from django.test import Client
from django.contrib.auth import get_user_model
from stores.models import Store, StoreMembership
from core.models import ChatConversation, ChatMessage

User = get_user_model()

store = Store.objects.get(slug='german-clothing')
m = StoreMembership.objects.filter(store=store, user__is_superuser=False).first()
customer = m.user if m else User.objects.filter(is_superuser=True).first()

ChatConversation.objects.filter(guest_name='Test Customer').delete()
conv = ChatConversation.objects.create(
    user=customer,
    guest_name='Test Customer',
    guest_email='test@example.com',
    store=store,
    session_key='testsession123',
)
ChatMessage.objects.create(
    conversation=conv,
    sender_type='customer',
    sender_name='Test Customer',
    message='Where is my order?',
)

c = Client()
c.force_login(customer)
resp = c.get('/accounts/chat/')
print('Status:', resp.status_code)
print('Content length:', len(resp.content))

# Find where "Test Customer" appears in content
idx = resp.content.find(b'Test Customer')
print('Test Customer found at index:', idx)
if idx >= 0:
    start = max(0, idx - 200)
    end = min(len(resp.content), idx + 200)
    print('Context:')
    print(resp.content[start:end].decode('utf-8', errors='replace'))
else:
    # Maybe the conversation list is empty because session_key doesn't match
    # Let's check what conversations are returned
    print('Checking conversations in view...')
    from core.models import ChatConversation
    print('All conversations for user:', ChatConversation.objects.filter(user=customer).count())
    print('Session key in test:', c.session.session_key)
    print('Test conversations:', ChatConversation.objects.filter(
        user=customer, session_key=c.session.session_key
    ).count())
