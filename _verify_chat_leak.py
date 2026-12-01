"""Throwaway verification: a logged-out client must not read a signed-in user's chat."""
import os
import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'e_stores.settings')
django.setup()

from django.test import Client
from django.contrib.auth import get_user_model
from core.models import ChatConversation, ChatMessage

User = get_user_model()

# Clean slate for repeated runs
ChatMessage.objects.all().delete()
ChatConversation.objects.all().delete()
User.objects.filter(email='leakprobe@example.com').delete()

user = User.objects.create_user(username='leakprobe', email='leakprobe@example.com', password='pw12345!')

# 1. The account starts a chat while signed in.
owner = Client()
assert owner.login(username='leakprobe', password='pw12345!'), 'owner login failed'
r = owner.post(
    '/chat/start/',
    data='{"message": "private order 12345 please"}',
    content_type='application/json',
)
conv_id = r.json()['conversation_id']
print(f'1. signed-in user started conversation {conv_id}')

# An admin replies; this must never be readable while logged out.
conv = ChatConversation.objects.get(pk=conv_id)
ChatMessage.objects.create(conversation=conv, sender_type='admin', sender_name='Support', message='SECRET: order 12345 shipped')

# 2. Same browser, now logged out, still holding the conversation id.
anon = Client()
for url in (f'/chat/poll/{conv_id}/', f'/chat/history/{conv_id}/'):
    resp = anon.get(url)
    print(f'2. logged-out GET {url} -> {resp.status_code}')
    assert resp.status_code == 404, f'LEAK: {url} returned {resp.status_code}'

r = anon.post('/chat/send/', data='{"conversation_id": %d, "message": "hijack"}' % conv_id, content_type='application/json')
print(f'2. logged-out POST /chat/send/ -> {r.status_code}')
assert r.status_code == 404, f'LEAK: send returned {r.status_code}'
assert not ChatMessage.objects.filter(message='hijack').exists(), 'LEAK: hijack message was written'

# 3. The signed-in owner still reads their own conversation normally.
resp = owner.get(f'/chat/poll/{conv_id}/')
assert resp.status_code == 200, f'owner lost access: {resp.status_code}'
assert any(m['message'].startswith('SECRET') for m in resp.json()['messages'])
print('3. signed-in owner still reads own conversation -> 200 OK')

# 4. A guest conversation is still reachable by its own session.
guest = Client()
r = guest.post('/chat/start/', data='{"name": "Guesty", "message": "hello"}', content_type='application/json')
gid = r.json()['conversation_id']
resp = guest.get(f'/chat/poll/{gid}/')
assert resp.status_code == 200, f'guest chat broken: {resp.status_code}'
print(f'4. guest conversation {gid} still works for its own session -> 200 OK')

# 5. A different signed-in user cannot read it either.
other = User.objects.create_user(username='otherprobe', password='pw12345!')
o = Client()
assert o.login(username='otherprobe', password='pw12345!')
resp = o.get(f'/chat/poll/{conv_id}/')
assert resp.status_code == 404, f'cross-account leak: {resp.status_code}'
print('5. other signed-in account cannot read conversation -> 404 OK')

# cleanup
ChatMessage.objects.all().delete()
ChatConversation.objects.all().delete()
User.objects.filter(username__in=['leakprobe', 'otherprobe']).delete()

print('\nALL CHECKS PASSED')