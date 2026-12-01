from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.utils import timezone

from core.models import ChatConversation, ChatMessage
from stores.models import Store


class ChatWidgetCsrfTests(TestCase):
    def test_widget_includes_a_usable_csrf_token_for_chat_posts(self):
        client = Client(enforce_csrf_checks=True)
        response = client.get('/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="csrfmiddlewaretoken"')

        csrf_token = client.cookies['csrftoken'].value
        response = client.post(
            '/chat/start/',
            data='{"name":"CSRF Test","message":"Hello"}',
            content_type='application/json',
            HTTP_X_CSRFTOKEN=csrf_token,
        )

        self.assertEqual(response.status_code, 200, response.content.decode())
        self.assertTrue(response.json()['success'])


class ShopAwareReplyContextTests(TestCase):
    def test_prompt_uses_current_shop_policy_not_marketplace_policy(self):
        from core.ai_reply import _get_store_context, build_system_prompt

        owner = get_user_model().objects.create_user(
            username='policy-context-vendor',
            password='password',
        )
        store = Store.objects.create(
            name='Policy Shop',
            slug='policy-shop-context',
            owner=owner,
            return_policy='Returns accepted within seven days.',
        )

        context = _get_store_context(store=store)
        prompt = build_system_prompt(context, store=store)

        self.assertIn('Returns accepted within seven days.', prompt)
        self.assertIn('Use the exact shop policy provided above', prompt)

    def test_ai_prompt_changes_for_vendor_and_customer_audiences(self):
        from core.ai_reply import (
            _cache_key_for_message,
            _get_store_context,
            build_system_prompt,
        )

        context = _get_store_context()
        vendor_prompt = build_system_prompt(context, audience='vendor')
        customer_prompt = build_system_prompt(context, audience='customer')

        self.assertIn('CURRENT USER ROLE: VENDOR', vendor_prompt)
        self.assertIn('/vendor/products/new/', vendor_prompt)
        self.assertIn('CURRENT USER ROLE: CUSTOMER OR GUEST', customer_prompt)
        self.assertNotIn('CURRENT USER ROLE: VENDOR', customer_prompt)
        self.assertNotEqual(
            _cache_key_for_message('How do I add products?', audience='vendor'),
            _cache_key_for_message('How do I add products?', audience='customer'),
        )


class VendorFirstChatFallbackTests(TestCase):
    def setUp(self):
        owner = get_user_model().objects.create_user(
            username='fallback-vendor',
            password='password',
        )
        self.store = Store.objects.create(
            name='Fallback Shop',
            slug='fallback-shop',
            owner=owner,
        )
        self.conversation = ChatConversation.objects.create(
            store=self.store,
            guest_name='Customer',
            session_key='fallback-session',
            status='open',
        )
        self.customer_message = ChatMessage.objects.create(
            conversation=self.conversation,
            sender_type='customer',
            sender_name='Customer',
            message='Can you help me with this?',
        )

    def age_customer_message(self, seconds):
        created_at = timezone.now() - timedelta(seconds=seconds)
        ChatMessage.objects.filter(pk=self.customer_message.pk).update(
            created_at=created_at,
        )
        self.customer_message.refresh_from_db()
        return created_at

    def test_shop_gets_twenty_seconds_before_fallback(self):
        from core.views import _maybe_send_vendor_fallback

        self.age_customer_message(19)
        with patch('core.views._try_auto_reply') as try_reply:
            _maybe_send_vendor_fallback(self.conversation, request=None)

        try_reply.assert_not_called()
        self.assertFalse(
            self.conversation.messages.filter(sender_name='Shop Support Bot').exists()
        )

    def test_fallback_runs_once_after_twenty_seconds(self):
        from core.views import _maybe_send_vendor_fallback

        self.age_customer_message(21)
        with patch('core.views._try_auto_reply', return_value='tier3') as try_reply:
            _maybe_send_vendor_fallback(self.conversation, request=None)
            _maybe_send_vendor_fallback(self.conversation, request=None)

        try_reply.assert_called_once()
        self.assertEqual(
            self.conversation.messages.filter(
                sender_name='Shop Support Bot',
                message__startswith="I couldn't verify that",
            ).count(),
            1,
        )

    def test_typing_extends_wait_until_sixty_seconds_after_customer_message(self):
        from core.views import _maybe_send_vendor_fallback

        message_time = self.age_customer_message(45)
        self.conversation.vendor_typing_since = message_time + timedelta(seconds=10)
        self.conversation.vendor_typing_at = timezone.now()
        self.conversation.save(update_fields=['vendor_typing_since', 'vendor_typing_at'])

        with patch('core.views._try_auto_reply') as try_reply:
            _maybe_send_vendor_fallback(self.conversation, request=None)

        try_reply.assert_not_called()

        self.age_customer_message(61)
        with patch('core.views._try_auto_reply', return_value='tier3') as try_reply:
            _maybe_send_vendor_fallback(self.conversation, request=None)

        try_reply.assert_called_once()

    def test_human_reply_prevents_fallback(self):
        from core.views import _maybe_send_vendor_fallback, _record_vendor_typing

        self.age_customer_message(61)
        ChatMessage.objects.create(
            conversation=self.conversation,
            sender_type='admin',
            sender_name='Shop Operator',
            message='I am checking this for you.',
        )

        with patch('core.views._try_auto_reply') as try_reply:
            _maybe_send_vendor_fallback(self.conversation, request=None)

        try_reply.assert_not_called()
        self.assertFalse(_record_vendor_typing(self.conversation.pk, True))

    def test_successful_bot_reply_does_not_block_vendor_typing_or_repeat(self):
        from core.views import _maybe_send_vendor_fallback, _record_vendor_typing

        self.age_customer_message(21)

        def send_bot_reply(conversation, message, request):
            ChatMessage.objects.create(
                conversation=conversation,
                sender_type='admin',
                sender_name='Olid Stores bot',
                message='Here is the verified information.',
                is_read=True,
            )
            return 'tier2'

        with patch('core.views._try_auto_reply', side_effect=send_bot_reply) as try_reply:
            _maybe_send_vendor_fallback(self.conversation, request=None)
            self.assertTrue(_record_vendor_typing(self.conversation.pk, True))
            _maybe_send_vendor_fallback(self.conversation, request=None)

        try_reply.assert_called_once()
        self.assertEqual(
            self.conversation.messages.filter(sender_name='Olid Stores bot').count(),
            1,
        )
