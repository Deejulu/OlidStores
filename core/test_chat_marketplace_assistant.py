from types import SimpleNamespace

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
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

    def test_identity_question_reports_signed_in_name_role_and_account_status(self):
        for question in ('Who am I?', 'What role am I?'):
            with self.subTest(question=question):
                tier, reply = self.ask(question, self.customer)

                self.assertEqual(tier, 'tier1')
                self.assertIn('marketplace-customer', reply)
                self.assertIn('role is customer', reply)
                self.assertIn('account is active', reply)

    def test_vendor_status_question_reports_user_and_shop_status_separately(self):
        self.vendor.is_active = False
        self.vendor.save(update_fields=['is_active'])

        tier, reply = self.ask('Is my vendor account active?', self.vendor)

        self.assertEqual(tier, 'tier1')
        self.assertIn('account is inactive', reply)
        self.assertIn('Vendor access is linked', reply)
        self.assertIn('First Vendor Shop: Active', reply)

    def test_admin_status_question_confirms_account_and_admin_access(self):
        admin = get_user_model().objects.create_user(
            username='marketplace-admin',
            password='password',
            role='admin',
            is_staff=True,
        )

        tier, reply = self.ask('Is my admin account active?', admin)

        self.assertEqual(tier, 'tier1')
        self.assertIn('account is active', reply)
        self.assertIn('role is admin', reply)
        self.assertIn('Admin access is enabled', reply)

    def test_vendor_order_and_payment_answers_only_use_their_own_shop(self):
        from decimal import Decimal

        from orders.models import PaymentTransaction

        own_order = Order.objects.create(
            store=self.first_store,
            user=self.customer,
            full_name='Own Shop Buyer',
            phone='08000000000',
            delivery_address='Own shop delivery address',
            total=Decimal('1250.00'),
            status='Pending',
        )
        Order.objects.create(
            store=self.last_store,
            user=self.other_customer,
            full_name='Other Shop Buyer',
            phone='08000000001',
            delivery_address='Other shop delivery address',
            total=Decimal('9900.00'),
            status='Pending',
        )
        PaymentTransaction.objects.create(
            store=self.first_store,
            order=own_order,
            reference='assistant-own-payment',
            amount=Decimal('1250.00'),
            currency='NGN',
            status='success',
        )
        PaymentTransaction.objects.create(
            store=self.last_store,
            reference='assistant-other-payment',
            amount=Decimal('9900.00'),
            currency='NGN',
            status='success',
        )

        tier, reply = self.ask(
            'Do I have any customer orders to do, and have customers made any payments?',
            self.vendor,
        )

        self.assertEqual(tier, 'tier1')
        self.assertIn(own_order.number, reply)
        self.assertIn('1 successful payment transaction', reply)
        self.assertIn('NGN 1,250.00', reply)
        self.assertNotIn('Other Shop Buyer', reply)
        self.assertNotIn('9,900.00', reply)
        self.assertIn('[Review your shop orders](/vendor/orders/)', reply)
        self.assertIn('[Open your payment history](/vendor/payments/)', reply)

    def test_vendor_product_and_low_stock_answers_only_list_their_own_products(self):
        from products.models import Product

        own_category = self.first_store.categories.create(name='Own Assistant Category')
        other_category = self.last_store.categories.create(name='Other Assistant Category')
        Product.objects.create(
            store=self.first_store,
            category=own_category,
            name='Own Low Stock Item',
            description='Own inventory item.',
            price=100,
            stock=2,
            reorder_level=5,
        )
        Product.objects.create(
            store=self.last_store,
            category=other_category,
            name='Other Vendor Low Stock Item',
            description='Another shop inventory item.',
            price=200,
            stock=1,
            reorder_level=5,
        )

        tier, reply = self.ask(
            'How many products do I have, and which are low stock?',
            self.vendor,
        )

        self.assertEqual(tier, 'tier1')
        self.assertIn('Your shop has 1 product(s)', reply)
        self.assertIn('Own Low Stock Item', reply)
        self.assertNotIn('Other Vendor Low Stock Item', reply)
        self.assertIn('[Manage your products](/vendor/products/)', reply)

    def test_vendor_applicant_is_directed_to_submit_draft_for_review(self):
        Store.objects.create(
            name='Draft Assistant Shop',
            slug='draft-assistant-shop',
            owner=self.customer,
            status=StoreStatus.DRAFT,
        )

        tier, reply = self.ask(
            'How do I submit my shop for approval?',
            self.customer,
        )

        self.assertEqual(tier, 'tier1')
        self.assertIn('has not been submitted for review', reply)
        self.assertIn('[Continue your shop application](/vendor/application/)', reply)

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
        self.assertIn('general shopping', welcome.lower())

    def test_vendor_faq_bank_answers_all_50_canonical_questions(self):
        from core.vendor_faq import VENDOR_FAQS, answer_vendor_faq
        from core.views import _handle_vendor_faq_query

        self.assertEqual(len(VENDOR_FAQS), 50)
        for faq in VENDOR_FAQS:
            with self.subTest(question=faq.question):
                self.assertEqual(answer_vendor_faq(faq.question), faq.answer)
                for phrase in faq.phrases:
                    self.assertEqual(answer_vendor_faq(phrase), faq.answer)
                self.assertEqual(
                    _handle_vendor_faq_query(
                        faq.question,
                        SimpleNamespace(user=self.vendor),
                    ),
                    faq.answer,
                )

    def test_customer_faq_bank_answers_all_70_questions_and_phrases(self):
        from core.customer_faq import CUSTOMER_FAQS, answer_customer_faq

        self.assertEqual(len(CUSTOMER_FAQS), 70)
        for faq in CUSTOMER_FAQS:
            with self.subTest(question=faq.question):
                self.assertEqual(answer_customer_faq(faq.question), faq.answer)
                for phrase in faq.phrases:
                    self.assertEqual(answer_customer_faq(phrase), faq.answer)

    def test_customer_faqs_are_available_to_every_chat_audience(self):
        admin = get_user_model().objects.create_user(
            username='customer-faq-admin',
            password='password',
            role='admin',
            is_staff=True,
        )

        for audience in (AnonymousUser(), self.customer, self.vendor, admin):
            with self.subTest(audience=audience):
                tier, reply = self.ask('How do I add a product to my cart?', audience)

                self.assertEqual(tier, 'tier1')
                self.assertIn('[Cart](/cart/)', reply)
                self.assertNotIn('/vendor/products/new/', reply)

    def test_account_payment_status_intents_are_not_replaced_by_customer_faqs(self):
        for question in (
            'What is my refund status?',
            'How do I check whether an online payment went through?',
        ):
            with self.subTest(question=question):
                tier, reply = self.ask(question, self.customer)

                self.assertEqual(tier, 'tier1')
                self.assertIn("I don't see any orders or payments", reply)
                self.assertNotIn('contact', reply.lower())

    def test_customer_payout_setup_question_gets_vendor_feature_explanation(self):
        tier, reply = self.ask(
            'How can I check whether payout setup is complete?',
            self.customer,
        )

        self.assertEqual(tier, 'tier1')
        self.assertIn('Payout setup is for vendors', reply)
        self.assertIn('refund status', reply)
        self.assertNotIn('/vendor/payout/', reply)
        self.assertNotIn('Paystack', reply)

    def test_vendor_payout_setup_question_keeps_vendor_instructions(self):
        tier, reply = self.ask(
            'How can I check whether payout setup is complete?',
            self.vendor,
        )

        self.assertEqual(tier, 'tier1')
        self.assertIn('[Payout setup](/vendor/payout/)', reply)
        self.assertIn('Shop approval and payout setup are separate', reply)

    def test_vendor_faqs_are_not_shared_with_non_vendor_accounts(self):
        from core.views import _handle_vendor_faq_query

        reply = _handle_vendor_faq_query(
            'Where do I open my Vendor Dashboard?',
            SimpleNamespace(user=self.customer),
        )

        self.assertIsNone(reply)

    def test_admin_chat_modes_keep_the_account_role_and_gate_vendor_answers(self):
        from core.views import (
            _chat_audience,
            _handle_admin_faq_query,
            _handle_role_help_query,
            _handle_vendor_payout_setup_query,
            _handle_vendor_faq_query,
        )

        admin = get_user_model().objects.create_superuser(
            username='multi-role-marketplace-admin',
            email='multi-role-marketplace-admin@example.com',
            password='password',
        )
        admin_request = SimpleNamespace(
            user=admin,
            headers={'X-Chat-Mode': 'admin'},
        )
        customer_request = SimpleNamespace(
            user=admin,
            headers={'X-Chat-Mode': 'customer'},
        )
        vendor_request = SimpleNamespace(
            user=admin,
            headers={'X-Chat-Mode': 'vendor'},
        )

        self.assertEqual(_chat_audience(admin_request), 'admin')
        self.assertIn(
            '/admin-dashboard/orders/',
            _handle_admin_faq_query(
                'Where do I manage platform orders?',
                admin_request,
            ),
        )
        self.assertIsNone(_handle_vendor_faq_query(
            'How do I create a category for my products?',
            vendor_request,
        ))
        self.assertIn(
            'not linked to one',
            _handle_vendor_payout_setup_query(
                'How can I check whether payout setup is complete?',
                admin_request,
            ),
        )

        role_reply = _handle_role_help_query(
            'What role am I?',
            customer_request,
        )
        self.assertIn('account role is admin', role_reply)
        self.assertIn('currently in customer mode', role_reply)
        self.assertIsNone(_handle_admin_faq_query(
            'Where do I manage platform orders?',
            customer_request,
        ))

        StoreMembership.objects.create(
            user=admin,
            store=Store.objects.create(
                name='Admin-owned vendor context shop',
                slug='admin-owned-vendor-context-shop',
                owner=admin,
                status=StoreStatus.ACTIVE,
            ),
            role=StoreMembershipRole.OWNER,
        )

        self.assertEqual(_chat_audience(vendor_request), 'vendor')
        self.assertIn(
            '/vendor/categories/new/',
            _handle_vendor_faq_query(
                'How do I create a category for my products?',
                vendor_request,
            ),
        )
        self.assertIsNone(_handle_vendor_payout_setup_query(
            'How can I check whether payout setup is complete?',
            vendor_request,
        ))

    def test_vendor_faq_reply_is_sent_in_chat(self):
        tier, reply = self.ask(
            'How can I temporarily pause a product listing?',
            self.vendor,
        )

        self.assertEqual(tier, 'tier1')
        self.assertIn('[Products](/vendor/products/)', reply)
        self.assertIn('different from deleting', reply)
        gem_message = self.conversation.messages.filter(
            sender_type='admin',
        ).latest('pk')
        self.assertEqual(gem_message.assistant_mode, 'vendor')

    def test_auto_replies_are_scoped_to_the_selected_audience(self):
        from unittest.mock import patch
        from core.views import _try_auto_reply

        ChatAutoReply.objects.create(
            category='general',
            audience='vendor',
            question='Vendor-only workflow',
            keywords='vendor workflow check',
            response='Vendor setup instructions.',
        )

        with patch(
            'core.ai_reply.get_ai_reply',
            return_value=(None, 'tier3', {'reason': 'test'}),
        ):
            customer_tier = _try_auto_reply(
                self.conversation,
                'vendor workflow check',
                SimpleNamespace(user=self.customer),
            )

        self.assertEqual(customer_tier, 'tier3')
        self.assertNotIn(
            'Vendor setup instructions.',
            self.conversation.messages.values_list('message', flat=True),
        )

        vendor_tier, vendor_reply = self.ask('vendor workflow check', self.vendor)
        self.assertEqual(vendor_tier, 'tier1')
        self.assertEqual(vendor_reply, 'Vendor setup instructions.')

    def test_admin_reply_suggestions_respect_the_message_audience(self):
        from admin_dashboard.views import _get_chat_suggestion

        ChatAutoReply.objects.create(
            category='general',
            audience='customer',
            question='Customer guidance',
            keywords='shared setup instructions',
            response='Customer-safe response.',
            priority=10,
        )
        ChatAutoReply.objects.create(
            category='general',
            audience='vendor',
            question='Vendor guidance',
            keywords='shared setup instructions',
            response='Vendor-only response.',
            priority=100,
        )

        self.assertEqual(
            _get_chat_suggestion('shared setup instructions', 'customer')[0],
            'Customer-safe response.',
        )
        self.assertEqual(
            _get_chat_suggestion('shared setup instructions', 'vendor')[0],
            'Vendor-only response.',
        )

    def test_curated_faqs_accept_natural_language_variants(self):
        from core.customer_faq import answer_customer_faq
        from core.vendor_faq import answer_vendor_faq

        delivery_reply = answer_customer_faq(
            'Can you tell me how much does delivery cost?'
        )
        vendor_reply = answer_vendor_faq(
            'Where is my shop delivery starting point?'
        )

        self.assertIn('depend on the shop, destination, and items', delivery_reply)
        self.assertIn('[Delivery settings](/vendor/delivery/)', vendor_reply)

    def test_curated_faq_links_resolve_to_application_routes(self):
        import re
        from urllib.parse import urlsplit

        from django.urls import resolve
        from core.admin_faq import ADMIN_FAQS
        from core.customer_faq import CUSTOMER_FAQS
        from core.vendor_faq import VENDOR_FAQS

        for faq in (*ADMIN_FAQS, *CUSTOMER_FAQS, *VENDOR_FAQS):
            for target in re.findall(r'\]\(([^)]+)\)', faq.answer):
                if not target.startswith('/'):
                    continue
                with self.subTest(question=faq.question, target=target):
                    self.assertIsNotNone(resolve(urlsplit(target).path))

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
