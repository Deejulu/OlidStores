from django.contrib.auth import get_user_model
from django.test import TestCase

from core.models import ChatConversation, ChatMessage
from orders.models import Order
from stores.models import Store, StoreMembership, StoreStatus
from stores.notifications import (
    notify_shop_chat_message,
    notify_shop_payout,
)
from users.models_notification import Notification

User = get_user_model()


class VendorNotificationFanoutTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user('owner', 'o@e.com', 'pass')
        self.manager = User.objects.create_user('manager', 'm@e.com', 'pass')
        self.staff = User.objects.create_user('staff', 's@e.com', 'pass')
        self.other_vendor = User.objects.create_user('other', 'x@e.com', 'pass')
        self.store = Store.objects.create(
            name='Vendor Shop', slug='vendor-shop', owner=self.owner,
            status=StoreStatus.ACTIVE,
        )
        for u in (self.owner, self.manager, self.staff):
            StoreMembership.objects.create(user=u, store=self.store)
        StoreMembership.objects.create(
            user=self.other_vendor, store=Store.objects.create(
                name='Other', slug='other', owner=self.other_vendor,
                status=StoreStatus.ACTIVE,
            )
        )

    def test_new_shop_order_fans_out_to_all_members(self):
        # Creating the Order fires the post_save signal, which fans the vendor
        # notification out to every member of the shop the order landed in.
        order = Order.objects.create(
            store=self.store, user=self.owner, number='EST-1',
            full_name='Tunde Bakare', phone='08000000000',
            delivery_address='1 Test Street', total=100,
            status='pending', payment_method='paystack',
        )
        # Vendor-facing rows: one per member of THIS shop only.
        vendor_rows = Notification.objects.filter(
            notification_type='order', store=self.store
        )
        self.assertEqual(vendor_rows.count(), 3)
        recipients = set(vendor_rows.values_list('user', flat=True))
        self.assertEqual(recipients, {self.owner.id, self.manager.id, self.staff.id})
        # A different vendor's shop gets nothing.
        other_store = Store.objects.get(slug='other')
        self.assertEqual(
            Notification.objects.filter(store=other_store).count(), 0
        )

    def test_shop_chat_message_fans_out(self):
        conv = ChatConversation.objects.create(
            user=self.owner, store=self.store, status='open',
        )
        n = notify_shop_chat_message(conv, 'Hi vendor, when will my order arrive?')
        self.assertEqual(n, 3)
        self.assertEqual(
            Notification.objects.filter(
                notification_type='chat', conversation_id=conv.id
            ).count(), 3
        )

    def test_shop_payout_fans_out(self):
        n = notify_shop_payout(self.store, '50000.00', reference='TRF-123')
        self.assertEqual(n, 3)
        self.assertEqual(
            Notification.objects.filter(
                notification_type='vendor', store=self.store
            ).count(), 3
        )

    def test_no_store_means_no_notification(self):
        n = notify_shop_payout(None, '10.00')
        self.assertEqual(n, 0)
        self.assertEqual(Notification.objects.count(), 0)