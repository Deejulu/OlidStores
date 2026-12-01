from decimal import Decimal

from django.utils import timezone

from stores.utils import get_default_store
from django.test import TestCase, Client, override_settings, TransactionTestCase
from django.contrib.auth import get_user_model
from django.urls import reverse

from admin_dashboard.seed_vendors import SAMPLE_STORE_SLUG_PREFIX
from orders.models import Order, OrderItem, PaymentTransaction
from products.models import Category, Product
from stores.models import (
    Store,
    StoreAdjustment,
    StoreMembership,
    StoreMembershipRole,
    StoreStatus,
)
from users.models_activity import Activity

class SampleDataTest(TestCase):
    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_superuser(username='adm', email='adm@example.com', password='pass')
        # ensure role is admin so admin_role_required decorator allows access
        self.admin.role = 'admin'
        self.admin.is_staff = True
        self.admin.is_superuser = True
        self.admin.save()
        self.client = Client()
        self.client.force_login(self.admin)

    @override_settings(DEBUG=True)
    def test_generate_sample_users_are_customers(self):
        resp = self.client.get(reverse('admin_dashboard:generate_sample_data'))
        self.assertEqual(resp.status_code, 302)  # redirect to analytics
        User = get_user_model()
        samples = User.objects.filter(username__startswith='sample_user_')
        self.assertTrue(samples.exists())
        for u in samples:
            self.assertEqual(u.role, 'customer')
            self.assertFalse(u.is_staff)
            self.assertFalse(u.is_superuser)

class CustomUserDefaultsTest(TestCase):
    def test_default_role_is_customer(self):
        User = get_user_model()
        u = User.objects.create_user(username='newuser', email='new@example.com', password='x')
        self.assertEqual(u.role, 'customer')

class ContentManageImagesTest(TestCase):
    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_superuser(username='adm2', email='adm2@example.com', password='pass')
        self.admin.role='admin'
        self.admin.is_staff=True
        self.admin.is_superuser=True
        self.admin.save()
        self.client = Client()
        self.client.force_login(self.admin)

    def test_content_manage_banner_section(self):
        resp = self.client.get(reverse('admin_dashboard:content_manage'))
        self.assertEqual(resp.status_code, 200)
        # updated template — ensure banner section and quick-link are present
        self.assertIn('banner-section', resp.content.decode())
        self.assertIn('Homepage Banner', resp.content.decode())
        self.assertIn('Live Stat 1 Label', resp.content.decode())
        self.assertIn('Stat 2 Value', resp.content.decode())

    def test_ajax_save_content_returns_json(self):
        # Test that AJAX POST returns JSON success
        resp = self.client.post(reverse('admin_dashboard:content_manage'), {
            'about-title': 'AJAX',
            'about-content': 'ajax test content',
            'about-key': 'about',
            'contact-key': 'contact',
            'banner-key': 'homepage_banner',
            'banner-background_style': 'gradient_blue',
            # management form fields minimal
            'bimgs-TOTAL_FORMS': '0',
            'bimgs-INITIAL_FORMS': '0',
            'heros-TOTAL_FORMS': '0',
            'heros-INITIAL_FORMS': '0',
        }, **{'HTTP_X_REQUESTED_WITH':'XMLHttpRequest'})
        import json
        self.assertEqual(resp.status_code, 200)
        data = json.loads(resp.content)
        self.assertTrue(data.get('success'))

    def test_update_checkout_fees_via_content_manage(self):
        # POST to content manage to update checkout fees
        # Use non-AJAX POST (redirect on success) to avoid JS-only behavior in tests
        resp = self.client.post(reverse('admin_dashboard:content_manage'), {
            'about-title': 'About',
            'about-content': 'About',
            'about-key': 'about',
            'contact-key': 'contact',
            'banner-key': 'homepage_banner',
            'banner-background_style': 'gradient_blue',
            'checkout-key': 'checkout',
            'checkout-title': 'Checkout',
            'checkout-content': 'Checkout info',
            'checkout-delivery_fee_24h': '33.50',
            'checkout-delivery_fee_2d': '12.00',
            # minimal management form fields
            'bimgs-TOTAL_FORMS': '0',
            'bimgs-INITIAL_FORMS': '0',
            'heros-TOTAL_FORMS': '0',
            'heros-INITIAL_FORMS': '0',
        })
        # Non-AJAX POST should redirect on success
        self.assertIn(resp.status_code, (302, 200))
        # verify site content updated
        from core.models import SiteContent
        sc = SiteContent.objects.filter(key='checkout').first()
        self.assertIsNotNone(sc)
        self.assertEqual(float(sc.delivery_fee_24h), 33.50)
        self.assertEqual(float(sc.delivery_fee_2d), 12.00)

    def test_bulk_mark_shipped_sets_shipped_at(self):
        # create a sample order and use bulk action to mark shipped
        from orders.models import Order
        order = Order.objects.create(store=get_default_store(), full_name='Test', phone='123', email='t@t.com', delivery_address='X', total=10.0, status='Processing')
        resp = self.client.post(reverse('admin_dashboard:order_list'), {
            'bulk_action': 'mark_shipped',
            'order_ids': [str(order.id)]
        })
        self.assertEqual(resp.status_code, 302)
        order.refresh_from_db()
        self.assertEqual(order.status, 'Shipped')
        self.assertIsNotNone(order.shipped_at)

    def test_bulk_mark_delivered_sets_delivered_at(self):
        from orders.models import Order
        order = Order.objects.create(store=get_default_store(), full_name='Test', phone='123', email='t@t.com', delivery_address='X', total=10.0, status='Shipped')
        resp = self.client.post(reverse('admin_dashboard:order_list'), {
            'bulk_action': 'mark_delivered',
            'order_ids': [str(order.id)]
        })
        self.assertEqual(resp.status_code, 302)
        order.refresh_from_db()
        self.assertEqual(order.status, 'Delivered')
        self.assertIsNotNone(order.delivered_at)


class MarkAllReadTest(TestCase):
    """Verify the admin 'clear all' action marks unread chat messages read + feedback resolved."""

    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_superuser(username='admin_test', email='admin@test.com', password='testpass123')
        self.admin.role = 'admin'
        self.admin.is_staff = True
        self.admin.is_superuser = True
        self.admin.save()
        self.client = Client()
        self.client.force_login(self.admin)

    def _make_unread_chat(self):
        from core.models import ChatConversation, ChatMessage
        conv = ChatConversation.objects.create(subject='Support')
        ChatMessage.objects.create(
            conversation=conv, sender_type='customer', message='Hello?', is_read=False
        )
        return conv

    def test_mark_all_read_clears_unread_chats(self):
        from core.models import ChatMessage
        from users.models import Feedback
        self._make_unread_chat()
        self._make_unread_chat()
        Feedback.objects.create(user=self.admin, message='Great!', is_resolved=False)

        self.assertEqual(ChatMessage.objects.filter(sender_type='customer', is_read=False).count(), 2)
        self.assertEqual(Feedback.objects.filter(is_resolved=False).count(), 1)

        resp = self.client.post(reverse('admin_dashboard:mark_all_notifications_read'))
        self.assertEqual(resp.status_code, 302)

        self.assertEqual(ChatMessage.objects.filter(sender_type='customer', is_read=False).count(), 0)
        self.assertEqual(Feedback.objects.filter(is_resolved=False).count(), 0)

    def test_mark_all_read_clears_cache(self):
        from django.core.cache import cache
        from django.test import RequestFactory
        self._make_unread_chat()

        factory = RequestFactory()
        request = factory.get('/')
        request.user = self.admin

        from admin_dashboard.context_processors import admin_notifications
        result = admin_notifications(request)
        self.assertGreater(result['admin_unread_chats'], 0)

        resp = self.client.post(reverse('admin_dashboard:mark_all_notifications_read'))
        self.assertEqual(resp.status_code, 302)

        result = admin_notifications(request)
        self.assertEqual(result['admin_unread_chats'], 0)

    def test_mark_all_notifications_read_updates_chat_and_feedback(self):
        from core.models import ChatMessage
        from users.models import Feedback
        self._make_unread_chat()
        Feedback.objects.create(user=self.admin, message='Great service!', is_resolved=False)

        self.assertEqual(ChatMessage.objects.filter(sender_type='customer', is_read=False).count(), 1)
        self.assertEqual(Feedback.objects.filter(is_resolved=False).count(), 1)

        resp = self.client.post(reverse('admin_dashboard:mark_all_notifications_read'))
        self.assertEqual(resp.status_code, 302)

        self.assertEqual(ChatMessage.objects.filter(sender_type='customer', is_read=False).count(), 0)
        self.assertEqual(Feedback.objects.filter(is_resolved=False).count(), 0)


class ContactPageTests(TestCase):
    """The contact page must show info + a Start Chat button and contain NO form fields."""

    def setUp(self):
        self.client = Client(HTTP_HOST='127.0.0.1')

    def test_contact_page_get_has_start_chat_and_no_form_fields(self):
        resp = self.client.get('/contact/')
        self.assertEqual(resp.status_code, 200)
        content = resp.content.decode()
        # No contact-form fields should remain
        self.assertNotIn('name="name"', content)
        self.assertNotIn('name="email"', content)
        self.assertNotIn('name="message"', content)
        self.assertNotIn('name="subject"', content)
        self.assertNotIn('name="honeypot"', content)
        # Start Chat button must trigger the floating widget
        self.assertIn('startChatBtn', content)
        self.assertIn("getElementById('fcFabIcon').click()", content)


class AdminChatInboxTest(TestCase):
    """The admin inbox must return only chat conversations (no contact-message type)."""

    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_superuser(username='admchat', email='admchat@example.com', password='pass')
        self.admin.role = 'admin'
        self.admin.is_staff = True
        self.admin.is_superuser = True
        self.admin.save()
        self.client = Client()
        self.client.force_login(self.admin)
        from core.models import ChatConversation, ChatMessage
        self.conv = ChatConversation.objects.create(subject='Help')
        ChatMessage.objects.create(conversation=self.conv, sender_type='customer', message='Hi', is_read=False)

    def test_chat_list_shows_conversations_only(self):
        resp = self.client.get(reverse('admin_dashboard:chat_list'))
        self.assertEqual(resp.status_code, 200)
        self.assertIn(self.conv, resp.context['conversations'])


class UnifiedSampleDataTest(TransactionTestCase):
    """Tests for the unified Populate Sample Data / Delete Sample Data buttons."""
    reset_sequences = True

    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_superuser(username='adm_unified', email='adm_unified@example.com', password='pass')
        self.admin.role = 'admin'
        self.admin.is_staff = True
        self.admin.is_superuser = True
        self.admin.save()
        self.client = Client()
        self.client.force_login(self.admin)
        self.sample_post_data = {'confirmation': 'CONFIRM'}

    @override_settings(DEBUG=True)
    def test_populate_creates_sample_data_across_all_models(self):
        """Full populate creates expected record counts across every model, all flagged is_sample=True."""
        from products.models import Category, Product
        from orders.models import Order, OrderItem, PaymentTransaction

        resp = self.client.post(reverse('admin_dashboard:populate_sample_data_full'), data=self.sample_post_data)
        self.assertEqual(resp.status_code, 302)  # redirect to dashboard

        # Categories
        sample_cats = Category.objects.filter(is_sample=True)
        self.assertGreaterEqual(sample_cats.count(), 9)

        # Products
        sample_products = Product.objects.filter(is_sample=True)
        self.assertGreaterEqual(sample_products.count(), 120)

        # Customers
        User = get_user_model()
        sample_users = User.objects.filter(is_sample=True, role='customer')
        self.assertGreaterEqual(sample_users.count(), 5)

        # Orders
        sample_orders = Order.objects.filter(is_sample=True)
        self.assertGreater(sample_orders.count(), 0)

        # OrderItems
        sample_items = OrderItem.objects.filter(is_sample=True)
        self.assertGreater(sample_items.count(), 0)

        # PaymentTransactions
        sample_payments = PaymentTransaction.objects.filter(is_sample=True)
        self.assertGreater(sample_payments.count(), 0)

    @override_settings(DEBUG=True)
    def test_populate_twice_does_not_destroy_data(self):
        """Running populate a second time does not duplicate real-looking data or destroy anything."""
        from products.models import Category, Product
        from orders.models import Order, OrderItem, PaymentTransaction

        # First populate
        self.client.post(reverse('admin_dashboard:populate_sample_data_full'), data=self.sample_post_data)
        first_product_count = Product.objects.filter(is_sample=True).count()
        first_order_count = Order.objects.filter(is_sample=True).count()

        # Second populate
        self.client.post(reverse('admin_dashboard:populate_sample_data_full'), data=self.sample_post_data)
        second_product_count = Product.objects.filter(is_sample=True).count()
        second_order_count = Order.objects.filter(is_sample=True).count()

        # Product count should be the same (120 samples, not 240)
        self.assertEqual(first_product_count, second_product_count)
        # Orders may vary due to randomness, but should be in similar range
        self.assertAlmostEqual(first_order_count, second_order_count, delta=10)

    @override_settings(DEBUG=True)
    def test_real_data_survives_populate_and_delete(self):
        """Real (non-sample) records created before populate are untouched after both populate and delete-sample."""
        from products.models import Category, Product
        from orders.models import Order, OrderItem, PaymentTransaction

        # Create REAL data before populate
        real_cat = Category.objects.create(store=get_default_store(), name='Real Category', slug='real-category')
        real_product = Product.objects.create(store=get_default_store(), 
            name='Real Product',
            description='A real product',
            price=99.99,
            stock=10,
            category=real_cat,
            slug='real-product',
        )
        User = get_user_model()
        real_user = User.objects.create_user(
            username='real_customer',
            email='real@example.com',
            password='realpass123',
            role='customer',
        )
        real_order = Order.objects.create(store=get_default_store(), 
            user=real_user,
            full_name='Real Customer',
            phone='08012345678',
            email='real@example.com',
            delivery_address='123 Real Street',
            total=150.00,
            status='Processing',
        )
        real_item = OrderItem.objects.create(
            order=real_order,
            product=real_product,
            quantity=1,
            price=99.99,
        )
        real_payment = PaymentTransaction.objects.create(store=get_default_store(), 
            reference='REAL-PAYMENT-001',
            order=real_order,
            amount=150.00,
            currency='NGN',
            status='success',
        )

        # Run populate
        self.client.post(reverse('admin_dashboard:populate_sample_data_full'), data=self.sample_post_data)

        # Verify real data still exists
        self.assertTrue(Category.objects.filter(pk=real_cat.pk).exists())
        self.assertTrue(Product.objects.filter(pk=real_product.pk).exists())
        self.assertTrue(User.objects.filter(pk=real_user.pk).exists())
        self.assertTrue(Order.objects.filter(pk=real_order.pk).exists())
        self.assertTrue(OrderItem.objects.filter(pk=real_item.pk).exists())
        self.assertTrue(PaymentTransaction.objects.filter(pk=real_payment.pk).exists())

        # Verify real data is NOT flagged as sample
        real_cat.refresh_from_db()
        self.assertFalse(real_cat.is_sample)
        real_product.refresh_from_db()
        self.assertFalse(real_product.is_sample)
        real_user.refresh_from_db()
        self.assertFalse(real_user.is_sample)
        real_order.refresh_from_db()
        self.assertFalse(real_order.is_sample)

        # Run delete-sample
        self.client.post(reverse('admin_dashboard:delete_sample_data_full'), data=self.sample_post_data)

        # Verify real data STILL exists after delete
        self.assertTrue(Category.objects.filter(pk=real_cat.pk).exists())
        self.assertTrue(Product.objects.filter(pk=real_product.pk).exists())
        self.assertTrue(User.objects.filter(pk=real_user.pk).exists())
        self.assertTrue(Order.objects.filter(pk=real_order.pk).exists())
        self.assertTrue(OrderItem.objects.filter(pk=real_item.pk).exists())
        self.assertTrue(PaymentTransaction.objects.filter(pk=real_payment.pk).exists())

    @override_settings(DEBUG=True)
    def test_delete_removes_all_sample_data(self):
        """Delete removes all sample-flagged records across all models, in correct order."""
        from products.models import Category, Product
        from orders.models import Order, OrderItem, PaymentTransaction
        from stores.models import Store, StoreAdjustment, StoreMembership

        # First populate
        self.client.post(reverse('admin_dashboard:populate_sample_data_full'), data=self.sample_post_data)
        self.assertGreater(Product.objects.filter(is_sample=True).count(), 0)
        self.assertGreater(Order.objects.filter(is_sample=True).count(), 0)

        # Delete sample data
        resp = self.client.post(reverse('admin_dashboard:delete_sample_data_full'), data=self.sample_post_data)
        self.assertEqual(resp.status_code, 302)

        # Verify all sample data is gone
        self.assertEqual(Product.objects.filter(is_sample=True).count(), 0)
        self.assertEqual(Order.objects.filter(is_sample=True).count(), 0)
        self.assertEqual(OrderItem.objects.filter(is_sample=True).count(), 0)
        self.assertEqual(PaymentTransaction.objects.filter(is_sample=True).count(), 0)

        User = get_user_model()
        self.assertEqual(User.objects.filter(is_sample=True, role='customer').count(), 0)

        # The sample vendors leave nothing behind either. Store has no
        # is_sample column, so the seeded shops are keyed off their slug prefix,
        # and the two things that hang off a shop without carrying the flag -
        # append-only ledger adjustments and activity rows whose store is
        # SET_NULL - are removed explicitly.
        from admin_dashboard.seed_vendors import SAMPLE_STORE_SLUG_PREFIX
        self.assertEqual(
            Store.objects.filter(slug__startswith=SAMPLE_STORE_SLUG_PREFIX).count(), 0)
        self.assertEqual(StoreAdjustment.objects.count(), 0)
        self.assertFalse(StoreMembership.objects.filter(
            store__slug__startswith=SAMPLE_STORE_SLUG_PREFIX).exists())

    @override_settings(DEBUG=False)
    def test_populate_works_when_debug_false(self):
        """Populate view is accessible to admin even when DEBUG=False (admin gating, not DEBUG gating)."""
        resp = self.client.post(reverse('admin_dashboard:populate_sample_data_full'), data=self.sample_post_data)
        self.assertEqual(resp.status_code, 302)

    @override_settings(DEBUG=False)
    def test_delete_works_when_debug_false(self):
        """Delete view is accessible to admin even when DEBUG=False (admin gating, not DEBUG gating)."""
        resp = self.client.post(reverse('admin_dashboard:delete_sample_data_full'), data=self.sample_post_data)
        self.assertEqual(resp.status_code, 302)

    def test_populate_requires_admin(self):
        """Non-admin and anonymous users are redirected away from populate."""
        User = get_user_model()
        # Non-admin user
        non_admin = User.objects.create_user(
            username='regular', email='reg@example.com', password='pass', role='customer'
        )
        client2 = Client()
        client2.force_login(non_admin)
        resp = client2.post(reverse('admin_dashboard:populate_sample_data_full'), data=self.sample_post_data)
        self.assertEqual(resp.status_code, 302)

        # Anonymous (not logged in)
        client3 = Client()
        resp = client3.post(reverse('admin_dashboard:populate_sample_data_full'), data=self.sample_post_data)
        self.assertEqual(resp.status_code, 302)

    def test_delete_requires_admin(self):
        """Non-admin and anonymous users are redirected away from delete."""
        User = get_user_model()
        non_admin = User.objects.create_user(
            username='regular2', email='reg2@example.com', password='pass', role='customer'
        )
        client2 = Client()
        client2.force_login(non_admin)
        resp = client2.post(reverse('admin_dashboard:delete_sample_data_full'), data=self.sample_post_data)
        self.assertEqual(resp.status_code, 302)

        # Anonymous
        client3 = Client()
        resp = client3.post(reverse('admin_dashboard:delete_sample_data_full'), data=self.sample_post_data)
        self.assertEqual(resp.status_code, 302)

    def test_populate_requires_confirmation(self):
        """POST without confirmation='CONFIRM' is rejected and creates no data."""
        resp = self.client.post(reverse('admin_dashboard:populate_sample_data_full'), data={})
        self.assertEqual(resp.status_code, 302)
        from products.models import Product
        self.assertEqual(Product.objects.filter(is_sample=True).count(), 0)

    def test_delete_requires_confirmation(self):
        """POST without confirmation='CONFIRM' is rejected and leaves sample data intact."""
        self.client.post(reverse('admin_dashboard:populate_sample_data_full'), data=self.sample_post_data)
        from products.models import Product
        self.assertGreater(Product.objects.filter(is_sample=True).count(), 0)

        resp = self.client.post(reverse('admin_dashboard:delete_sample_data_full'), data={})
        self.assertEqual(resp.status_code, 302)
        self.assertGreater(Product.objects.filter(is_sample=True).count(), 0)

    def test_real_user_not_marked_sample_on_populate(self):
        """An existing real user whose username matches a sample username is NOT converted to sample."""
        from products.models import Category
        User = get_user_model()
        # Create a real user whose username matches one of the sample usernames
        real_user = User.objects.create_user(
            username='adaobi.sample',
            email='adaobi.real@example.com',
            password='realpass123',
            role='customer',
        )
        self.assertFalse(real_user.is_sample)

        self.client.post(reverse('admin_dashboard:populate_sample_data_full'), data=self.sample_post_data)

        real_user.refresh_from_db()
        self.assertFalse(real_user.is_sample)

    def test_real_category_not_marked_sample_on_populate(self):
        """An existing real category sharing a sample-category name is NOT converted to sample."""
        from products.models import Category
        # Create a real category with the same name as a sample category
        real_cat = Category.objects.create(store=get_default_store(), name='Electronics', slug='electronics-real', is_sample=False)
        self.assertFalse(real_cat.is_sample)

        self.client.post(reverse('admin_dashboard:populate_sample_data_full'), data=self.sample_post_data)

        real_cat.refresh_from_db()
        self.assertFalse(real_cat.is_sample)

    def test_sample_data_controls_only_render_on_product_inventory(self):
        """The unified sample-data controls have one canonical location."""
        resp = self.client.get(reverse('admin_dashboard:dashboard_home'))
        self.assertEqual(resp.status_code, 200)
        dashboard_content = resp.content.decode()
        self.assertNotIn('Populate Sample Data', dashboard_content)
        self.assertNotIn('Delete Sample Data', dashboard_content)

        resp = self.client.get(reverse('admin_dashboard:product_list'))
        self.assertEqual(resp.status_code, 200)
        inventory_content = resp.content.decode()
        self.assertEqual(inventory_content.count('Populate Sample Data'), 1)
        self.assertEqual(inventory_content.count('Delete Sample Data'), 1)

    def test_dashboard_has_no_sample_task_script_or_duplicate_controls(self):
        resp = self.client.get(reverse('admin_dashboard:dashboard_home'))
        content = resp.content.decode()
        self.assertNotIn('populate-loading-overlay-full', content)
        self.assertNotIn('startSampleTask', content)

    def test_normal_product_form_creation_is_not_sample_and_survives_delete(self):
        from products.models import Category, Product

        category = Category.objects.create(store=get_default_store(), name='Manual Products', slug='manual-products')
        response = self.client.post(reverse('admin_dashboard:product_create'), {
            'name': 'David Manual Product',
            'description': 'A real product created by an administrator.',
            'price': '49.99',
            'size': 'medium',
            'stock': '7',
            'reorder_level': '2',
            'category': category.pk,
            'is_editable': 'on',
        })
        self.assertEqual(response.status_code, 302)
        product = Product.objects.get(name='David Manual Product')
        self.assertFalse(product.is_sample)

        from admin_dashboard.populate_tasks import do_delete_sample_data_full
        do_delete_sample_data_full()
        self.assertTrue(Product.objects.filter(pk=product.pk).exists())

    def test_buttons_do_not_render_for_non_admin(self):
        """Sample Data section does NOT render for non-admin users (redirected away)."""
        User = get_user_model()
        non_admin = User.objects.create_user(
            username='regular3', email='reg3@example.com', password='pass', role='customer'
        )
        client2 = Client()
        client2.force_login(non_admin)
        resp = client2.get(reverse('admin_dashboard:dashboard_home'))
        self.assertEqual(resp.status_code, 302)  # non-admin redirected away from dashboard

    @override_settings(DEBUG=True)
    def test_populate_requires_post(self):
        """Populate view only accepts POST requests."""
        resp = self.client.get(reverse('admin_dashboard:populate_sample_data_full'))
        self.assertEqual(resp.status_code, 302)  # redirect

    @override_settings(DEBUG=True)
    def test_delete_requires_post(self):
        """Delete view only accepts POST requests."""
        resp = self.client.get(reverse('admin_dashboard:delete_sample_data_full'))
        self.assertEqual(resp.status_code, 302)  # redirect


class OrderListAjaxTest(TestCase):
    """Tests for the AJAX tab-switching endpoint on the admin order list page."""

    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_superuser(username='ajaxadmin', email='ajax@example.com', password='pass')
        self.admin.role = 'admin'
        self.admin.is_staff = True
        self.admin.is_superuser = True
        self.admin.save()
        self.client = Client()
        self.client.force_login(self.admin)
        from orders.models import Order
        self.o1 = Order.objects.create(store=get_default_store(), full_name='Alice', phone='111', email='alice@example.com', delivery_address='A', total=100, status='Pending')
        self.o2 = Order.objects.create(store=get_default_store(), full_name='Bob', phone='222', email='bob@example.com', delivery_address='B', total=200, status='Processing')
        self.o3 = Order.objects.create(store=get_default_store(), full_name='Carol', phone='333', email='carol@example.com', delivery_address='C', total=300, status='Shipped')

    def test_ajax_get_returns_json(self):
        resp = self.client.get(reverse('admin_dashboard:order_list_ajax'), {'status': 'Pending'}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(resp.status_code, 200)
        import json
        data = json.loads(resp.content)
        self.assertIn('html', data)
        self.assertIn('counts', data)
        self.assertIn('current_filter', data)
        self.assertEqual(data['current_filter'], 'Pending')
        self.assertEqual(data['counts']['pending'], 1)
        self.assertEqual(data['counts']['total'], 3)

    def test_non_ajax_get_redirects(self):
        resp = self.client.get(reverse('admin_dashboard:order_list_ajax'), {'status': 'Pending'})
        self.assertEqual(resp.status_code, 302)

    def test_post_returns_405(self):
        resp = self.client.post(reverse('admin_dashboard:order_list_ajax'), {'status': 'Pending'}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(resp.status_code, 405)

    def test_ajax_html_contains_order_data(self):
        resp = self.client.get(reverse('admin_dashboard:order_list_ajax'), {'status': 'Shipped'}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        import json
        data = json.loads(resp.content)
        self.assertIn('Carol', data['html'])
        self.assertIn('300', data['html'])

    def test_ajax_all_orders(self):
        resp = self.client.get(reverse('admin_dashboard:order_list_ajax'), HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        import json
        data = json.loads(resp.content)
        self.assertEqual(data['current_filter'], '')
        self.assertEqual(data['counts']['total'], 3)
        self.assertIn('html', data)

    def test_ajax_attention_filter(self):
        resp = self.client.get(reverse('admin_dashboard:order_list_ajax'), {'status': 'attention'}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        import json
        data = json.loads(resp.content)
        self.assertEqual(data['current_filter'], 'attention')
        self.assertEqual(data['counts']['attention'], 2)
        self.assertIn('Alice', data['html'])
        self.assertIn('Bob', data['html'])
        self.assertNotIn('Carol', data['html'])

    def test_ajax_search_filter(self):
        resp = self.client.get(reverse('admin_dashboard:order_list_ajax'), {'search': 'Alice'}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        import json
        data = json.loads(resp.content)
        self.assertIn('Alice', data['html'])
        self.assertNotIn('Bob', data['html'])

    def test_ajax_counts_are_total_not_filtered(self):
        resp = self.client.get(reverse('admin_dashboard:order_list_ajax'), {'status': 'Shipped'}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        import json
        data = json.loads(resp.content)
        self.assertEqual(data['counts']['total'], 3)
        self.assertEqual(data['counts']['shipped'], 1)
        self.assertEqual(data['counts']['pending'], 1)
        self.assertEqual(data['counts']['processing'], 1)

    def test_order_list_page_contains_ajax_script(self):
        resp = self.client.get(reverse('admin_dashboard:order_list'))
        self.assertEqual(resp.status_code, 200)
        content = resp.content.decode()
        self.assertIn('/admin-dashboard/orders/ajax/', content)
        self.assertIn('filterOrders', content)
        self.assertIn('X-Requested-With', content)

    def test_order_list_page_has_orders_dynamic_container(self):
        resp = self.client.get(reverse('admin_dashboard:order_list'))
        self.assertEqual(resp.status_code, 200)
        content = resp.content.decode()
        self.assertIn('id="ordersDynamic"', content)


class PostLogoutAdminAccessTest(TestCase):
    """Verify admin-only views are inaccessible after logout or for non-admin users."""

    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_superuser(username='secadmin', email='secadmin@example.com', password='pass')
        self.admin.role = 'admin'
        self.admin.is_staff = True
        self.admin.is_superuser = True
        self.admin.save()
        self.customer = User.objects.create_user(username='customer', email='cust@example.com', password='pass', role='customer')
        self.client = Client()

    def test_feedback_list_requires_admin(self):
        resp = self.client.get(reverse('admin_dashboard:feedback_list'))
        self.assertEqual(resp.status_code, 302)
        self.assertIn('login', resp.url)

    def test_feedback_list_blocks_customer(self):
        self.client.force_login(self.customer)
        resp = self.client.get(reverse('admin_dashboard:feedback_list'))
        self.assertEqual(resp.status_code, 302)

    def test_feedback_list_allows_admin(self):
        self.client.force_login(self.admin)
        resp = self.client.get(reverse('admin_dashboard:feedback_list'))
        self.assertEqual(resp.status_code, 200)

    def test_post_logout_feedback_list_redirects(self):
        self.client.force_login(self.admin)
        self.client.post(reverse('users:logout'))
        resp = self.client.get(reverse('admin_dashboard:feedback_list'))
        self.assertEqual(resp.status_code, 302)
        self.assertIn('login', resp.url)

    def test_post_logout_admin_views_redirect(self):
        admin_urls = [
            'admin_dashboard:dashboard_home',
            'admin_dashboard:product_list',
            'admin_dashboard:order_list',
            'admin_dashboard:customer_list',
            'admin_dashboard:analytics_dashboard',
            'admin_dashboard:content_manage',
            'admin_dashboard:chat_list',
            'admin_dashboard:payments_dashboard',
        ]
        self.client.force_login(self.admin)
        self.client.post(reverse('users:logout'))
        for url_name in admin_urls:
            resp = self.client.get(reverse(url_name))
            self.assertEqual(resp.status_code, 302, msg=f'{url_name} did not redirect after logout')
            self.assertIn('login', resp.url, msg=f'{url_name} did not redirect to login after logout')


class SessionInvalidationTest(TestCase):
    """Verify logout fully destroys the session and clears the session cookie."""

    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='sessionuser', email='s@example.com', password='pass', role='customer')
        self.client = Client()

    def test_logout_clears_session_data(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.session.get('_auth_user_id'), str(self.user.pk))
        resp = self.client.post(reverse('users:logout'))
        self.assertEqual(resp.status_code, 200)
        self.assertIsNone(self.client.session.get('_auth_user_id'))

    def test_logout_clears_session_cookie(self):
        self.client.force_login(self.user)
        resp = self.client.post(reverse('users:logout'))
        self.assertEqual(resp.status_code, 200)
        cookie = self.client.cookies.get('sessionid')
        self.assertIsNotNone(cookie)
        self.assertEqual(cookie.value, '')
        self.assertIn('1970', cookie.get('expires', ''))

    def test_old_session_cannot_be_reused_after_logout(self):
        self.client.force_login(self.user)
        old_session_id = self.client.session.session_key
        self.client.post(reverse('users:logout'))
        self.client = Client()
        self.client.cookies['sessionid'] = old_session_id
        resp = self.client.get(reverse('core:home'))
        self.assertFalse(resp.context['user'].is_authenticated)


class CustomerFacingPostLogoutTest(TestCase):
    """Customer-facing pages must not retain logged-in state after logout."""

    def setUp(self):
        User = get_user_model()
        self.customer = User.objects.create_user(username='custlogout', email='cl@example.com', password='pass', role='customer')
        self.client = Client()

    def test_profile_redirects_after_logout(self):
        self.client.force_login(self.customer)
        self.client.post(reverse('users:logout'))
        resp = self.client.get(reverse('users:profile'))
        self.assertEqual(resp.status_code, 302)
        self.assertIn('login', resp.url)

    def test_dashboard_redirects_after_logout(self):
        self.client.force_login(self.customer)
        self.client.post(reverse('users:logout'))
        resp = self.client.get(reverse('users:dashboard'))
        self.assertEqual(resp.status_code, 302)
        self.assertIn('login', resp.url)

    def test_orders_history_redirects_after_logout(self):
        self.client.force_login(self.customer)
        self.client.post(reverse('users:logout'))
        resp = self.client.get(reverse('users:order_history'))
        self.assertEqual(resp.status_code, 302)
        self.assertIn('login', resp.url)

    def test_admin_dashboard_blocks_customer_after_logout(self):
        self.client.force_login(self.customer)
        self.client.post(reverse('users:logout'))
        resp = self.client.get(reverse('admin_dashboard:dashboard_home'))
        self.assertEqual(resp.status_code, 302)
        self.assertIn('login', resp.url)


class PopulateDeleteSampleCycleTest(TestCase):
    """Verify populate sample and delete sample work correctly end-to-end."""

    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_superuser(username='sampleadmin', email='sampleadmin@example.com', password='pass')
        self.admin.role = 'admin'
        self.admin.is_staff = True
        self.admin.is_superuser = True
        self.admin.save()
        self.client = Client()
        self.client.force_login(self.admin)

    def test_populate_sample_creates_120_products_with_is_sample_true(self):
        from admin_dashboard.populate_tasks import do_populate_sample_data_full
        from products.models import Product

        initial_products = Product.objects.count()
        result = do_populate_sample_data_full()

        total_products = Product.objects.count()
        sample_products = Product.objects.filter(is_sample=True)
        # 120 is the platform catalogue in the default store. The tool now also
        # seeds whole sample vendors, so the sample total is that plus their own
        # products; scoping the original claim to the default store is what keeps
        # it intact instead of quietly dropping it. The two counts are reported
        # separately in the summary for the same reason.
        self.assertEqual(sample_products.filter(store=get_default_store()).count(), 120)
        self.assertEqual(result['products'], 120)
        self.assertEqual(result['vendor_products'], sample_products.count() - 120)
        self.assertGreater(sample_products.count(), 120)
        self.assertEqual(total_products, initial_products + sample_products.count())
        for p in sample_products[:5]:
            self.assertTrue(p.is_sample)

    def test_delete_sample_removes_all_sample_products(self):
        from admin_dashboard.populate_tasks import do_populate_sample_data_full, do_delete_sample_data_full
        from products.models import Product, Category

        do_populate_sample_data_full()
        sample_count_before = Product.objects.filter(is_sample=True).count()
        self.assertGreater(sample_count_before, 0)

        result = do_delete_sample_data_full()

        sample_count_after = Product.objects.filter(is_sample=True).count()
        self.assertEqual(sample_count_after, 0)
        self.assertIn('products', result)
        self.assertEqual(result['products'], sample_count_before)

    def test_delete_sample_removes_sample_categories_without_products(self):
        from admin_dashboard.populate_tasks import do_populate_sample_data_full, do_delete_sample_data_full
        from products.models import Category

        do_populate_sample_data_full()
        sample_cats_before = Category.objects.filter(is_sample=True).count()
        self.assertGreater(sample_cats_before, 0)

        do_delete_sample_data_full()

        sample_cats_after = Category.objects.filter(is_sample=True).count()
        self.assertEqual(sample_cats_after, 0)

    def test_populate_then_delete_returns_to_original_product_count(self):
        from admin_dashboard.populate_tasks import do_populate_sample_data_full, do_delete_sample_data_full
        from products.models import Product

        initial_count = Product.objects.filter(is_sample=False).count()
        do_populate_sample_data_full()
        do_delete_sample_data_full()
        final_count = Product.objects.filter(is_sample=False).count()
        self.assertEqual(final_count, initial_count)

    def test_delete_sample_removes_products_from_shop_page(self):
        """After Delete Sample Data, the customer-facing Shop page should not show deleted sample products."""
        from admin_dashboard.populate_tasks import do_populate_sample_data_full, do_delete_sample_data_full
        from products.models import Product
        from django.test import Client

        # Populate sample data
        do_populate_sample_data_full()
        sample_products = list(Product.objects.filter(is_sample=True).values_list('name', flat=True))
        self.assertGreater(len(sample_products), 0)

        # Sample rows are not public stock: the platform catalog and the vendor
        # shop pages both filter is_sample, and the legacy Shop page now applies
        # the same rule. Asserted here so the sample-data screens cannot start
        # advertising demo products again without this test noticing.
        client = Client()
        resp = client.get('/shop/')
        self.assertEqual(resp.status_code, 200)
        for name in sample_products[:5]:  # Check first 5 to avoid too many assertions
            self.assertNotIn(name.encode(), resp.content)

        # Delete sample data
        do_delete_sample_data_full()

        # Verify sample products are gone from database
        self.assertEqual(Product.objects.filter(is_sample=True).count(), 0)

        # Verify shop page no longer shows deleted sample products
        resp = client.get('/shop/')
        self.assertEqual(resp.status_code, 200)
        for name in sample_products[:5]:
            self.assertNotIn(name.encode(), resp.content)


@override_settings(VENDOR_MODE=True)
class SampleVendorSeedTests(TestCase):
    """The seeded sample vendors, and the rules they exist to demonstrate.

    These assert the SHAPE of the fixture and the rules it has to obey. The
    numbers per shop are asserted as ranges rather than exact counts, because a
    catalogue is allowed to grow; what must never change is that each shop is
    genuinely its own tenant.
    """

    def setUp(self):
        from admin_dashboard.populate_tasks import do_populate_sample_data_full
        self.result = do_populate_sample_data_full()
        self.stores = {
            store.slug: store
            for store in Store.objects.filter(
                slug__startswith=SAMPLE_STORE_SLUG_PREFIX).order_by('slug')
        }

    # -- the fixture ------------------------------------------------------- #

    def test_five_vendors_are_seeded_each_with_its_own_catalogue(self):
        self.assertEqual(len(self.stores), 5)
        self.assertEqual(self.result['stores'], 5)

        for slug, store in self.stores.items():
            with self.subTest(shop=slug):
                self.assertTrue(store.tagline)
                self.assertTrue(store.about)
                self.assertTrue(store.return_policy)
                self.assertTrue(store.contact_email)
                self.assertTrue(store.contact_phone)

                categories = list(store.categories.all())
                self.assertGreaterEqual(len(categories), 2)
                products = list(store.products.all())
                self.assertGreaterEqual(len(products), 10)
                self.assertLessEqual(len(products), 20)
                for product in products:
                    self.assertTrue(product.is_sample)
                    self.assertEqual(product.store_id, store.pk)
                    self.assertIsNotNone(product.image)

                # A catalogue with nothing at or below its reorder level leaves
                # the low-stock panel on the vendor dashboard empty.
                self.assertTrue(
                    any(p.stock <= p.reorder_level for p in products),
                    'no low-stock product in this shop',
                )

    def test_each_shop_owns_its_own_categories(self):
        names = {store.slug: set(store.categories.values_list('name', flat=True))
                 for store in self.stores.values()}
        self.assertEqual(len({frozenset(value) for value in names.values()}), 5,
                         'two shops ended up with an identical taxonomy')

    def test_publication_flags_vary_and_a_suspended_shop_still_opts_in(self):
        suspended = self.stores[f'{SAMPLE_STORE_SLUG_PREFIX}sunrise-fresh-mart']
        self.assertEqual(suspended.status, StoreStatus.SUSPENDED)
        # Opted in to both listings, and absent from them anyway: this is the
        # case that proves the status is the gate and not the flag.
        self.assertTrue(suspended.is_listed_in_directory)
        self.assertTrue(suspended.is_listed_in_catalog)

        awaiting = self.stores[f'{SAMPLE_STORE_SLUG_PREFIX}ember-pottery-studio']
        self.assertEqual(awaiting.status, StoreStatus.SUBMITTED)

        directories = {store.is_listed_in_directory for store in self.stores.values()}
        catalogs = {store.is_listed_in_catalog for store in self.stores.values()}
        self.assertIn(True, directories)
        self.assertIn(False, directories)
        self.assertIn(True, catalogs)
        self.assertIn(False, catalogs)

        # The two flags are independent, so some shop has to disagree on them.
        self.assertTrue(any(
            store.is_listed_in_directory != store.is_listed_in_catalog
            for store in self.stores.values()
        ))

        # Per-product catalog override: NULL inherits, FALSE hides one line.
        override = Product.objects.filter(
            store__in=self.stores.values(), is_listed_in_catalog=False).count()
        self.assertGreaterEqual(override, 1)

    def test_each_vendor_owns_its_shop_through_a_membership_not_a_role(self):
        User = get_user_model()
        for slug, store in self.stores.items():
            with self.subTest(shop=slug):
                membership = StoreMembership.objects.get(store=store)
                self.assertEqual(membership.role, StoreMembershipRole.OWNER)
                self.assertEqual(membership.user_id, store.owner_id)
                self.assertTrue(membership.user.is_sample)
                # Authority is the membership. The role field stays 'customer'
                # exactly as it does on the real vendor signup path.
                self.assertEqual(membership.user.role, 'customer')
        self.assertTrue(User.objects.filter(is_sample=True).exists())

    def test_orders_span_the_status_lifecycle_with_items_delivery_and_tracking(self):
        live = [store for store in self.stores.values()
                if store.status in (StoreStatus.ACTIVE, StoreStatus.SUSPENDED)]
        self.assertEqual(len(live), 4)

        for store in live:
            with self.subTest(shop=store.slug):
                orders = list(Order.objects.filter(store=store).select_related(None))
                self.assertGreater(len(orders), 0)
                statuses = {order.status for order in orders}
                self.assertLessEqual({'Pending', 'Processing', 'Shipped',
                                      'Delivered', 'Cancelled'}, statuses)

                fees = set()
                for order in orders:
                    self.assertEqual(order.store_id, store.pk)
                    items = list(order.items.all())
                    self.assertGreater(len(items), 0)
                    for item in items:
                        self.assertTrue(item.is_sample)
                        self.assertEqual(item.product.store_id, store.pk)
                    self.assertEqual(
                        order.total,
                        sum((i.price * i.quantity for i in items), Decimal('0.00')),
                    )
                    self.assertIsNotNone(order.delivery_band)
                    self.assertEqual(order.delivery_band.store_id, store.pk)
                    fees.add(order.delivery_fee)
                    if order.status in ('Shipped', 'Delivered', 'Completed'):
                        self.assertTrue(order.tracking_number)
                self.assertGreater(len(fees), 1,
                                   'every order in this shop has the same delivery fee')

        # The shop awaiting approval cannot have been checked out of.
        awaiting = self.stores[f'{SAMPLE_STORE_SLUG_PREFIX}ember-pottery-studio']
        self.assertEqual(Order.objects.filter(store=awaiting).count(), 0)

    def test_order_dates_are_spread_over_time_not_all_the_same_second(self):
        orders = Order.objects.filter(store__in=self.stores.values())
        self.assertGreater(orders.count(), 20)
        # created_at is auto_now_add, so the dates the seed worked out are only
        # real if they were written back after the INSERT. Every order claiming
        # the same second is the tell that they were not.
        stamps = list(orders.values_list('created_at', flat=True))
        self.assertGreater(len(set(stamps)), orders.count() // 2)
        newest = max(stamps)
        oldest = min(stamps)
        self.assertGreater((newest - oldest).days, 60)
        self.assertLess((timezone.now() - newest).days, 30)

        # And the same for the platform's own sample orders, which used to all
        # land on the moment populate ran.
        platform = Order.objects.filter(
            store=get_default_store(), is_sample=True).values_list('created_at', flat=True)
        self.assertGreater(len(set(platform)), 20)

    def test_payments_link_to_their_own_shop_and_order(self):
        for payment in PaymentTransaction.objects.filter(
                store__in=self.stores.values()):
            self.assertTrue(payment.is_sample)
            self.assertEqual(payment.store_id, payment.order.store_id)
            self.assertEqual(
                payment.amount,
                payment.order.total + payment.order.delivery_fee,
            )
            self.assertIn(payment.status, ('success', 'failed'))

    # -- the isolation rule ------------------------------------------------ #

    def test_a_vendor_only_sees_the_buyers_of_their_own_shop(self):
        User = get_user_model()
        harmony = self.stores[f'{SAMPLE_STORE_SLUG_PREFIX}harmony-farms']
        ojota = self.stores[f'{SAMPLE_STORE_SLUG_PREFIX}ojota-naturals']
        harmony_buyers = set(Order.objects.filter(store=harmony).values_list('user_id', flat=True))
        ojota_buyers = set(Order.objects.filter(store=ojota).values_list('user_id', flat=True))

        self.assertGreater(len(harmony_buyers), 1)
        self.assertGreater(len(ojota_buyers), 1)
        # Someone bought from both shops, which is the case that makes the two
        # lists genuinely different rather than disjoint by accident.
        self.assertTrue(harmony_buyers & ojota_buyers)
        # And plenty of people bought from one but not the other.
        self.assertTrue(harmony_buyers - ojota_buyers)
        self.assertTrue(ojota_buyers - harmony_buyers)

        self.client.force_login(harmony.owner)
        response = self.client.get(reverse('stores_vendor:customers'))
        self.assertEqual(response.status_code, 200)
        listed = {row['email'] for row in response.context['customers']}
        self.assertEqual(
            listed,
            set(Order.objects.filter(store=harmony).values_list('email', flat=True)),
        )
        ojota_only = ojota_buyers - harmony_buyers
        for user_id in ojota_only:
            self.assertNotIn(User.objects.get(pk=user_id).email, listed)

    def test_a_vendor_only_sees_their_own_orders_and_money(self):
        harmony = self.stores[f'{SAMPLE_STORE_SLUG_PREFIX}harmony-farms']
        tailor = self.stores[f'{SAMPLE_STORE_SLUG_PREFIX}lagos-tailor-house']

        self.client.force_login(harmony.owner)
        orders = self.client.get(reverse('stores_vendor:orders'))
        self.assertEqual(orders.status_code, 200)
        for order in orders.context['orders']:
            self.assertEqual(order.store_id, harmony.pk)

        payments = self.client.get(reverse('stores_vendor:payments'))
        self.assertEqual(payments.status_code, 200)
        for line in payments.context['lines']:
            self.assertEqual(line.order.store_id, harmony.pk)

        # Another vendor's order is a 404 here, not a page with someone else's
        # delivery address on it.
        other = Order.objects.filter(store=tailor).first()
        detail = self.client.get(reverse('stores_vendor:order_detail', args=[other.pk]))
        self.assertEqual(detail.status_code, 404)

    def test_one_vendor_outstanding_balance_is_negative_and_the_rest_are_not(self):
        from stores.ledger import ledger_for, store_adjustments

        negatives = []
        for store in self.stores.values():
            summary = ledger_for(store)
            if store.orders.exists():
                self.assertGreater(store_adjustments(store), Decimal('0.00'))
            if summary.outstanding < 0:
                negatives.append(store.slug)
        self.assertEqual(negatives, [f'{SAMPLE_STORE_SLUG_PREFIX}sunrise-fresh-mart'])

        suspended = self.stores[negatives[0]]
        self.assertEqual(suspended.status, StoreStatus.SUSPENDED)

    def test_payout_display_rows_exist_and_one_split_group_is_stale(self):
        from stores.ledger import current_commission_rate
        from stores.payouts import is_split_stale, split_enabled

        # Display rows only. Payouts stay unwired, so nothing in this seed has
        # moved money and checkout must not be sending a split code.
        self.assertFalse(split_enabled())

        wired = [store for store in self.stores.values()
                 if store.paystack_split_code]
        self.assertGreaterEqual(len(wired), 2)
        stale = [store.slug for store in wired if is_split_stale(store)]
        self.assertEqual(len(stale), 1, f'expected one stale split, got {stale}')

        for store in self.stores.values():
            if store.paystack_split_code:
                self.assertTrue(store.paystack_subaccount_code)
                self.assertTrue(store.bank_name)
                self.assertTrue(store.account_number)
                self.assertIsNotNone(store.paystack_split_commission_rate)
                if not is_split_stale(store):
                    self.assertEqual(
                        Decimal(store.paystack_split_commission_rate),
                        Decimal(current_commission_rate()),
                    )

    def test_activity_is_seeded_for_every_shop_across_all_four_types(self):
        for store in self.stores.values():
            with self.subTest(shop=store.slug):
                types = set(Activity.objects.filter(store=store)
                            .values_list('activity_type', flat=True))
                # Interest is written for every shop. An 'order' row can only
                # exist where an order does, so a shop awaiting approval has
                # three of the four types - which is what its vendor feed shows.
                self.assertLessEqual({'view', 'cart_add', 'wishlist_add'}, types)
                if store.orders.exists():
                    self.assertIn('order', types)
                else:
                    self.assertNotIn('order', types)

        # Buyers are named on the order activity; interest is not.
        self.client.force_login(self.stores[f'{SAMPLE_STORE_SLUG_PREFIX}harmony-farms'].owner)
        response = self.client.get(reverse('stores_vendor:activity'))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['buyers'])
        self.assertTrue(response.context['interest'])

    # -- publication on the public surfaces -------------------------------- #

    def test_suspended_shop_is_absent_from_the_shop_directory(self):
        response = self.client.get(reverse('stores_platform:directory'))
        self.assertEqual(response.status_code, 200)
        listed = {card['slug'] for card in response.context['shops']}
        self.assertNotIn(f'{SAMPLE_STORE_SLUG_PREFIX}sunrise-fresh-mart', listed)
        # The shop that opted out of the directory is absent too, and the ones
        # that opted in are present, so the assertion above is about the status
        # and not about the directory simply being empty.
        self.assertNotIn(f'{SAMPLE_STORE_SLUG_PREFIX}ojota-naturals', listed)
        self.assertIn(f'{SAMPLE_STORE_SLUG_PREFIX}harmony-farms', listed)
        self.assertIn(f'{SAMPLE_STORE_SLUG_PREFIX}lagos-tailor-house', listed)

    def test_suspended_shop_is_absent_from_the_catalog(self):
        """The catalog publishes listed, active shops - and nothing else.

        Checked against the same public queryset the view itself uses rather than
        against one page of results, because "absent" has to mean absent from the
        whole listing and not merely pushed onto page two.

        The per-shop and per-product catalog flags are asserted here too: the
        shop that opted out, and the single product in each opted-in shop that
        hides itself, must both be missing. Those are the three rules the catalog
        has, and this is the only public page that shows all of them at once.
        """
        from stores.publication import catalog_published_products, sample_data_visible

        published = set(
            catalog_published_products().values_list('store__slug', flat=True))

        self.assertNotIn(f'{SAMPLE_STORE_SLUG_PREFIX}sunrise-fresh-mart', published,
                         'the suspended shop must not reach the catalog')
        self.assertNotIn(f'{SAMPLE_STORE_SLUG_PREFIX}ember-pottery-studio', published,
                         'the shop awaiting approval must not reach the catalog')
        self.assertNotIn(f'{SAMPLE_STORE_SLUG_PREFIX}lagos-tailor-house', published,
                         'the shop that opted out of the catalog must not reach it')

        hidden = Product.objects.filter(
            store__in=self.stores.values(), is_listed_in_catalog=False)
        self.assertGreaterEqual(hidden.count(), 1)
        self.assertFalse(
            catalog_published_products().filter(
                pk__in=[product.pk for product in hidden]).exists(),
            'a product that hid itself from the catalog is still published',
        )

        if sample_data_visible():
            # Only meaningful while demo rows are published at all, which is a
            # local setting rather than something this tool controls.
            self.assertIn(f'{SAMPLE_STORE_SLUG_PREFIX}harmony-farms', published)

        response = self.client.get(reverse('stores_platform:catalog'))
        self.assertEqual(response.status_code, 200)
        for product in response.context['products']:
            self.assertNotEqual(
                product.store_id,
                self.stores[f'{SAMPLE_STORE_SLUG_PREFIX}sunrise-fresh-mart'].pk,
            )

    def test_a_suspended_shop_cannot_be_reached_through_its_own_storefront(self):
        suspended = self.stores[f'{SAMPLE_STORE_SLUG_PREFIX}sunrise-fresh-mart']
        response = self.client.get(reverse('stores:shop_home', args=[suspended.slug]))
        self.assertEqual(response.status_code, 404)


class SampleVendorCleanupTests(TestCase):
    """The delete-sample cycle must return the database to what it was."""

    def setUp(self):
        # The platform's own shop is created on first use rather than by this
        # tool, so it is warmed up before the snapshot is taken. It is not sample
        # data and the delete routine must not touch it; without this, the test
        # would be measuring the platform's own bootstrap.
        get_default_store()

    def _counts(self):
        return {
            'stores': Store.objects.count(),
            'products': Product.objects.count(),
            'categories': Category.objects.count(),
            'orders': Order.objects.count(),
            'order_items': OrderItem.objects.count(),
            'payments': PaymentTransaction.objects.count(),
            'users': get_user_model().objects.count(),
            'memberships': StoreMembership.objects.count(),
            'adjustments': StoreAdjustment.objects.count(),
            'activities': Activity.objects.count(),
        }

    def test_populate_then_delete_restores_every_count(self):
        from admin_dashboard.populate_tasks import (
            do_delete_sample_data_full, do_populate_sample_data_full,
        )

        before = self._counts()
        summary = do_populate_sample_data_full()
        self.assertGreater(summary['stores'], 0)

        populated = self._counts()
        self.assertGreater(populated['stores'], before['stores'])
        self.assertGreater(populated['products'], before['products'])
        self.assertGreater(populated['orders'], before['orders'])

        do_delete_sample_data_full()
        self.assertEqual(self._counts(), before)

    def test_populate_twice_does_not_duplicate_the_vendors(self):
        from admin_dashboard.populate_tasks import do_populate_sample_data_full

        do_populate_sample_data_full()
        first = self._counts()
        do_populate_sample_data_full()
        self.assertEqual(self._counts(), first)

    def test_a_real_vendor_shop_is_never_deleted(self):
        """A hand-created shop must survive, whatever its slug looks like."""
        from admin_dashboard.populate_tasks import do_delete_sample_data_full, do_populate_sample_data_full
        from stores.models import Store, StoreMembership

        owner = get_user_model().objects.create_user(username='real-vendor', password='pw')
        real = Store.objects.create(
            name='A Real Shop', slug='a-real-shop', owner=owner,
            status=StoreStatus.ACTIVE, is_listed_in_directory=True,
        )
        StoreMembership.objects.create(user=owner, store=real)

        do_populate_sample_data_full()
        do_delete_sample_data_full()

        self.assertTrue(Store.objects.filter(pk=real.pk).exists())
        self.assertTrue(StoreMembership.objects.filter(store=real).exists())
        self.assertTrue(get_user_model().objects.filter(pk=owner.pk).exists())

