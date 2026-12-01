from types import SimpleNamespace

from django.contrib.auth import get_user_model
from django.test import TestCase

from core.models import ChatAutoReply, ChatConversation, ChatMessage
from orders.models import Order, OrderItem
from stores.models import Store, StoreMembership, StoreMembershipRole, StoreStatus


class MarketplaceAssistantTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.customer = user_model.objects.create_user(
            username='marketplace-customer',
            password='password',
        )
        self.other_customer = user_model.objects.create_user(
            username='other-marketplace-customer',
            password='password',
        )
        self.vendor = user_model.objects.create_user(
            username='marketplace-vendor',
            password='password',
        )
        self.other_vendor = user_model.objects.create_user(
            username='other-marketplace-vendor',
            password='password',
        )
        self.first_store = Store.objects.create(
            name='First Vendor Shop',
            slug='first-vendor-assistant',
            owner=self.vendor,
            status=StoreStatus.ACTIVE,
            is_listed_in_directory=True,
        )
        StoreMembership.objects.create(
            user=self.vendor,
            store=self.first_store,
            role=StoreMembershipRole.OWNER,
        )
        self.last_store = Store.objects.create(
            name='Latest Vendor Shop',
            slug='latest-vendor-assistant',
            owner=self.other_vendor,
            status=StoreStatus.ACTIVE,
            is_listed_in_directory=True,
        )
        self.hidden_store = Store.objects.create(
            name='Unlisted Vendor Shop',
            slug='unlisted-vendor-assistant',
            owner=user_model.objects.create_user(
                username='unlisted-vendor-assistant',
                password='password',
            ),
            status=StoreStatus.ACTIVE,
            is_listed_in_directory=False,
        )
        self.conversation = ChatConversation.objects.create(
            user=self.customer,
            store=self.first_store,
            subject='Support',
        )

    def ask(self, text, user=None):
        request = SimpleNamespace(user=user or self.customer)
        from core.views import _try_auto_reply

        tier = _try_auto_reply(self.conversation, text, request)
        reply = self.conversation.messages.filter(
            sender_type='admin',
        ).order_by('-pk').first()
        return tier, reply.message if reply else ''

    def test_available_vendor_count_only_includes_public_active_shops(self):
        from core.views import _handle_marketplace_question

        reply = _handle_marketplace_question('How many vendors are available?')

        self.assertIn('2 publicly listed vendor shops', reply)
        self.assertIn('/stores/shops/', reply)

    def test_navigation_answers_point_to_real_orders_and_receipt_pages(self):
        from core.views import _handle_marketplace_question

        order_reply = _handle_marketplace_question('Where can I see my orders?')
        receipt_reply = _handle_marketplace_question('Where can I download my receipt?')

        self.assertIn('/accounts/orders/', order_reply)
        self.assertIn('/cart/history/', receipt_reply)

    def test_general_site_guide_explains_how_to_shop(self):
        from core.views import _handle_marketplace_question

        reply = _handle_marketplace_question('How does this website work?')

        self.assertIn('/stores/shops/', reply)
        self.assertIn('/stores/catalog/', reply)
        self.assertIn('/cart/', reply)

    def test_vendor_product_and_category_question_gets_vendor_instructions(self):
        ChatAutoReply.objects.create(
            category='orders',
            question='Customer ordering',
            keywords='add product, product category',
            response='Browse products, add them to your cart, and checkout.',
            priority=100,
        )

        tier, reply = self.ask(
            'How do I put in my own product and categories?',
            self.vendor,
        )

        self.assertEqual(tier, 'tier1')
        self.assertIn('/vendor/categories/new/', reply)
        self.assertIn('/vendor/products/new/', reply)
        self.assertNotIn('add them to your cart', reply)

    def test_customer_is_not_given_vendor_dashboard_access_as_an_instruction(self):
        tier, reply = self.ask(
            'How do I add my own product and category?',
            self.customer,
        )

        self.assertEqual(tier, 'tier1')
        self.assertIn('/accounts/signup/', reply)
        self.assertIn('I want to sell', reply)
        self.assertNotIn('/vendor/products/new/', reply)
        self.assertIn('/stores/catalog/', reply)

    def test_vendor_welcome_message_lists_vendor_tools(self):
        from core.views import _send_welcome_message

        _send_welcome_message(
            self.conversation,
            request=SimpleNamespace(user=self.vendor),
        )
        welcome = self.conversation.messages.filter(
            sender_name='GEM',
        ).latest('pk').message

        self.assertIn('vendor assistant', welcome.lower())
        self.assertIn('/vendor/', welcome)
        self.assertIn('categories', welcome.lower())

    def test_last_order_includes_shop_and_item_across_the_marketplace(self):
        from django.utils import timezone
        from datetime import timedelta

        from products.models import Product

        previous_order = Order.objects.create(
            store=self.first_store,
            user=self.customer,
            full_name='Customer',
            phone='08000000000',
            delivery_address='Address',
            total=100,
        )
        latest_order = Order.objects.create(
            store=self.last_store,
            user=self.customer,
            full_name='Customer',
            phone='08000000000',
            delivery_address='Address',
            total=200,
        )
        Order.objects.filter(pk=previous_order.pk).update(
            created_at=timezone.now() - timedelta(days=2),
        )
        item = Product.objects.create(
            store=self.last_store,
            category=self.last_store.categories.create(name='Chat Assistant Test'),
            name='Latest Order Product',
            description='An item included in the most recent order.',
            price=200,
        )
        OrderItem.objects.create(
            order=latest_order,
            product=item,
            quantity=2,
            price=100,
        )
        Order.objects.create(
            store=self.first_store,
            user=self.other_customer,
            full_name='Other Customer',
            phone='08000000001',
            delivery_address='Other Address',
            total=999,
        )

        tier, reply = self.ask(
            'What vendor did I last had ordered from?',
            self.customer,
        )

        self.assertEqual(tier, 'tier1')
        self.assertIn('Latest Vendor Shop', reply)
        self.assertIn('Latest Order Product', reply)
        self.assertIn(latest_order.number, reply)
        self.assertNotIn(previous_order.number, reply)
        self.assertNotIn('Other Customer', reply)

    def test_guest_is_asked_to_sign_in_for_last_order_question(self):
        from django.contrib.auth.models import AnonymousUser

        tier, reply = self.ask(
            'What was my last order?',
            AnonymousUser(),
        )

        self.assertEqual(tier, 'tier1')
        self.assertIn('sign in', reply.lower())

    def test_unrelated_vendor_question_does_not_trigger_wrong_item_faq(self):
        ChatAutoReply.objects.create(
            category='orders',
            question='Received Wrong Item',
            keywords='different from what i ordered',
            response='We will arrange a free exchange for the wrong item.',
        )

        tier, reply = self.ask(
            'What vendor did I last had ordered from?',
            self.customer,
        )

        self.assertEqual(tier, 'tier1')
        self.assertIn("don't see any orders", reply.lower())
        self.assertNotIn('free exchange', reply.lower())

    def test_one_generic_keyword_does_not_trigger_stock_faq(self):
        ChatAutoReply.objects.create(
            category='products',
            question='Product Availability',
            keywords='available',
            response='Check product availability on the product page.',
        )
        from core.views import _try_auto_reply
        from unittest.mock import patch

        with patch(
            'core.ai_reply.get_ai_reply',
            return_value=(None, 'tier3', {'reason': 'test'}),
        ):
            tier = _try_auto_reply(
                self.conversation,
                'What vendor did I last had ordered from?',
                SimpleNamespace(user=self.customer),
            )

        self.assertEqual(tier, 'tier1')
        self.assertFalse(
            self.conversation.messages.filter(
                message='Check product availability on the product page.',
            ).exists()
        )
