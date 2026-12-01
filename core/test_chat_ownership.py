from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from core.models import ChatConversation, ChatMessage


class ChatOwnershipTests(TestCase):
	"""A conversation must only ever be readable by whoever owns it.

	`CustomUser.phone`-style blank matching used to let a logged-out browser
	read the previous account's messages: `session_key` is blank on every
	signed-in thread, and logging out drops the session cookie, so the guest
	lookup matched it.
	"""

	def setUp(self):
		user_model = get_user_model()
		self.user = user_model.objects.create_user(
			username='chat-owner', password='password',
		)
		self.other = user_model.objects.create_user(
			username='chat-other', password='password',
		)
		self.conv = ChatConversation.objects.create(
			user=self.user, subject='Private', status='open',
		)
		ChatMessage.objects.create(
			conversation=self.conv, sender_type='customer',
			sender_name='Owner', message='My order 12345 please',
		)
		ChatMessage.objects.create(
			conversation=self.conv, sender_type='admin',
			sender_name='Support', message='SECRET: order 12345 shipped',
		)
		# The browser that was signed in still remembers the conversation id.
		self.anon = Client()

	def test_logged_out_client_cannot_read_signed_in_conversation(self):
		for url in (f'/chat/poll/{self.conv.pk}/', f'/chat/history/{self.conv.pk}/'):
			with self.subTest(url=url):
				self.assertEqual(self.anon.get(url).status_code, 404)

	def test_logged_out_client_cannot_send_into_signed_in_conversation(self):
		resp = self.anon.post(
			'/chat/send/',
			data={'conversation_id': self.conv.pk, 'message': 'hijack'},
			content_type='application/json',
		)
		self.assertEqual(resp.status_code, 404)
		self.assertFalse(ChatMessage.objects.filter(message='hijack').exists())

	def test_another_signed_in_user_cannot_read_it(self):
		self.client.force_login(self.other)
		self.assertEqual(self.client.get(f'/chat/poll/{self.conv.pk}/').status_code, 404)

	def test_owner_still_reads_own_conversation(self):
		self.client.force_login(self.user)
		resp = self.client.get(f'/chat/poll/{self.conv.pk}/')
		self.assertEqual(resp.status_code, 200)
		messages = [m['message'] for m in resp.json()['messages']]
		self.assertIn('SECRET: order 12345 shipped', messages)

	def test_guest_conversation_still_works_for_its_own_session(self):
		guest = Client()
		resp = guest.post(
			'/chat/start/',
			data={'name': 'Guesty', 'message': 'hello'},
			content_type='application/json',
		)
		conv_id = resp.json()['conversation_id']
		self.assertEqual(guest.get(f'/chat/poll/{conv_id}/').status_code, 200)
		# ...and stays private to that session.
		self.assertEqual(self.anon.get(f'/chat/poll/{conv_id}/').status_code, 404)