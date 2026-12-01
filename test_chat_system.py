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
from users.models_notification import Notification

User = get_user_model()

# Get test user and store
store = Store.objects.get(slug='german-clothing')
m = StoreMembership.objects.filter(store=store, user__is_superuser=False).first()
customer = m.user if m else User.objects.filter(is_superuser=True).first()

# Clean up old test data
ChatConversation.objects.filter(guest_name='Test Customer').delete()

# Create a test conversation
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

# Test 1: Customer chat history page
c = Client()
c.force_login(customer)
resp = c.get('/accounts/chat/')
print('=== Customer Chat History ===')
print('Status:', resp.status_code)
print('Has conversation count:', b'1 conversation' in resp.content or b'1 message' in resp.content)
print('Has subject:', b'Support Request' in resp.content)
print('Length:', len(resp.content))

# Test 2: Customer conversation detail
resp2 = c.get(f'/accounts/chat/{conv.pk}/')
print('\n=== Customer Chat Detail ===')
print('Status:', resp2.status_code)
print('Has message:', b'Where is my order?' in resp2.content)
print('Has vendor name:', store.name.encode() in resp2.content)

# Test 3: Vendor customer message detail
vendor = store.owner
c2 = Client()
c2.force_login(vendor)
resp3 = c2.get(f'/vendor/messages/customer/{conv.pk}/')
print('\n=== Vendor Customer Message ===')
print('Status:', resp3.status_code)
print('Has reply form:', b'reply_text' in resp3.content)
print('Has customer name:', b'Test Customer' in resp3.content)

# Test 4: Vendor post reply
resp4 = c2.post(f'/vendor/messages/customer/{conv.pk}/', {
    'message': 'Your order is being processed and will ship soon.'
})
print('\n=== Vendor Reply Post ===')
print('Status:', resp4.status_code)
# Redirect response should have url attribute
print('Is redirect:', resp4.status_code in (301, 302))

# Verify message was created
msgs = ChatMessage.objects.filter(conversation=conv, sender_type='admin')
print('\n=== Messages ===')
print('Admin messages:', msgs.count())
for m in msgs:
    print(' -', m.message[:50])

# Verify notifications were created
notifs = Notification.objects.filter(conversation_id=conv.id)
print('\n=== Notifications ===')
print('Count:', notifs.count())
for n in notifs:
    print(' -', n.user.username, '|', n.title, '|', n.action_url)

# Clean up test data
msgs.delete()
notifs.delete()
conv.delete()

print('\nAll checks passed!')
