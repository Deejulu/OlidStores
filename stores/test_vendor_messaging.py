from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse

from core.models import ChatConversation

from .models import (
	Store,
	StoreMembership,
	StoreStatus,
	VendorConversation,
	VendorMessage,
)


@override_settings(VENDOR_MODE=True)
class VendorMessagingTests(TestCase):
	def setUp(self):
		user_model = get_user_model()
		self.admin = user_model.objects.create_superuser(
			username='vendor-chat-admin',
			email='chat-admin@example.test',
			password='password',
		)
		self.vendor = user_model.objects.create_user(
			username='vendor-chat-owner',
			password='password',
		)
		self.other_vendor = user_model.objects.create_user(
			username='other-vendor-chat-owner',
			password='password',
		)
		self.store = Store.objects.create(
			name='Private Chat Shop',
			slug='private-chat-shop',
			owner=self.vendor,
			status=StoreStatus.ACTIVE,
		)
		self.other_store = Store.objects.create(
			name='Other Private Chat Shop',
			slug='other-private-chat-shop',
			owner=self.other_vendor,
			status=StoreStatus.ACTIVE,
		)
		StoreMembership.objects.create(user=self.vendor, store=self.store)
		StoreMembership.objects.create(user=self.other_vendor, store=self.other_store)
		self.conversation = VendorConversation.objects.create(
			store=self.store,
			subject='Payout question',
		)
		VendorMessage.objects.create(
			conversation=self.conversation,
			sender_type=VendorMessage.SENDER_VENDOR,
			sender=self.vendor,
			sender_name='Vendor Chat Owner',
			message='Please help with my payout.',
		)

	def test_vendor_can_create_private_thread(self):
		self.client.force_login(self.vendor)
		response = self.client.post(reverse('stores_vendor:message_new'), {
			'subject': 'Product question',
			'message': 'Please advise.',
		})
		conversation = VendorConversation.objects.get(subject='Product question')
		self.assertEqual(response.status_code, 302)
		self.assertEqual(conversation.store, self.store)
		self.assertEqual(conversation.messages.get().sender, self.vendor)
		self.assertEqual(ChatConversation.objects.count(), 0)

	def test_empty_vendor_message_shows_required_field_errors(self):
		self.client.force_login(self.vendor)
		response = self.client.post(reverse('stores_vendor:message_new'), {})
		self.assertEqual(response.status_code, 200)
		self.assertIn('subject', response.context['form'].errors)
		self.assertIn('message', response.context['form'].errors)
		self.assertFalse(
			VendorConversation.objects.exclude(pk=self.conversation.pk).exists(),
		)

	def test_vendor_cannot_access_another_stores_conversation(self):
		other_conversation = VendorConversation.objects.create(
			store=self.other_store,
			subject='Other shop thread',
		)
		self.client.force_login(self.vendor)
		response = self.client.get(
			reverse('stores_vendor:message', args=[other_conversation.pk]),
		)
		self.assertEqual(response.status_code, 404)

	def test_vendor_can_reply_to_own_open_conversation(self):
		self.client.force_login(self.vendor)
		response = self.client.post(
			reverse('stores_vendor:message', args=[self.conversation.pk]),
			{'message': 'Here is more information.'},
		)
		self.assertEqual(response.status_code, 302)
		self.assertEqual(self.conversation.messages.count(), 2)

	def test_admin_can_read_and_reply_to_vendor_conversation(self):
		self.client.force_login(self.admin)
		response = self.client.get(
			reverse('stores_admin:admin_vendor_message', args=[self.conversation.pk]),
		)
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, 'Please help with my payout.')

		response = self.client.post(
			reverse('stores_admin:admin_vendor_message', args=[self.conversation.pk]),
			{'message': 'We are reviewing this.'},
		)
		self.assertEqual(response.status_code, 302)
		self.assertEqual(self.conversation.messages.count(), 2)
		self.assertEqual(
			self.conversation.messages.order_by('-pk').first().sender_type,
			VendorMessage.SENDER_ADMIN,
		)

	def test_non_superuser_cannot_read_vendor_conversations(self):
		self.client.force_login(self.vendor)
		response = self.client.get(reverse('stores_admin:admin_vendor_messages'))
		self.assertEqual(response.status_code, 302)

	def test_admin_can_close_and_reopen_a_conversation(self):
		self.client.force_login(self.admin)
		url = reverse(
			'stores_admin:admin_vendor_message',
			args=[self.conversation.pk],
		)
		response = self.client.post(url, {'action': 'close'})
		self.assertEqual(response.status_code, 302)
		self.conversation.refresh_from_db()
		self.assertEqual(self.conversation.status, VendorConversation.STATUS_CLOSED)

		response = self.client.post(url, {'action': 'reopen'})
		self.assertEqual(response.status_code, 302)
		self.conversation.refresh_from_db()
		self.assertEqual(self.conversation.status, VendorConversation.STATUS_OPEN)

	def test_vendor_messages_are_append_only(self):
		message = self.conversation.messages.first()
		message.message = 'Edited'
		with self.assertRaises(ValidationError):
			message.save()


@override_settings(VENDOR_MODE=True)
class ProductReturnPolicyTests(TestCase):
	def test_product_page_displays_shop_return_policy(self):
		from decimal import Decimal

		from django.contrib.auth import get_user_model
		from django.urls import reverse

		from products.models import Category, Product

		owner = get_user_model().objects.create_user(
			username='policy-shop-owner',
			password='password',
		)
		store = Store.objects.create(
			name='Policy Shop',
			slug='policy-shop',
			owner=owner,
			status=StoreStatus.ACTIVE,
			return_policy='Returns accepted within seven days.',
		)
		category = Category.objects.create(store=store, name='Policy category')
		product = Product.objects.create(
			store=store,
			category=category,
			name='Policy product',
			description='A product with a stated policy.',
			price=Decimal('10.00'),
			stock=5,
		)
		response = self.client.get(
			reverse('stores:shop_product_detail', args=[store.slug, product.slug]),
		)
		self.assertEqual(response.status_code, 200)
		# The platform's own returns policy, linked, not this shop's text. A
		# per-shop promise on a product page meant what a customer read depended
		# on which shop they landed on, and nothing reconciled the two.
		self.assertContains(response, 'returns policy')
		self.assertContains(response, reverse('core:returns_policy'))
		# A vendor-written return policy is customer-facing prose the platform
		# owns now; it must not render on a product page.
		self.assertNotContains(response, store.return_policy)
