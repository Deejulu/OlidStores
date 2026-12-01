from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.messages.middleware import MessageMiddleware
from django.contrib.sessions.middleware import SessionMiddleware
from django.test import RequestFactory, TestCase

from stores.admin_views import store_record_payout
from stores.models import Store, StoreMembership, StoreStatus
from users.models_notification import Notification

User = get_user_model()


class PayoutNotificationTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_superuser('payoutowner', 'po@e.com', 'pass')
        self.manager = User.objects.create_user('payoutmanager', 'pm@e.com', 'pass')
        self.store = Store.objects.create(
            name='Vendor Shop', slug='vendor-shop', owner=self.owner,
            status=StoreStatus.ACTIVE,
        )
        StoreMembership.objects.create(user=self.owner, store=self.store)
        StoreMembership.objects.create(user=self.manager, store=self.store)

    def _request(self, data):
        rf = RequestFactory()
        req = rf.post('/x/', data)
        SessionMiddleware(lambda r: None).process_request(req)
        MessageMiddleware(lambda r: None).process_request(req)
        req.user = self.owner
        return req

    def test_recording_a_payout_notifies_every_shop_member(self):
        resp = store_record_payout(
            self._request({'amount': '50000.00', 'note': 'TRF-123'}),
            self.store.slug,
        )
        self.assertEqual(resp.status_code, 302)
        rows = Notification.objects.filter(store=self.store)
        self.assertEqual(rows.count(), 2)
        self.assertEqual(
            set(rows.values_list('user', flat=True)),
            {self.owner.id, self.manager.id},
        )
        self.assertEqual(rows.filter(notification_type='vendor').count(), 2)

    def test_invalid_amount_does_not_create_a_payout_or_notification(self):
        resp = store_record_payout(
            self._request({'amount': '-50', 'note': 'bad'}),
            self.store.slug,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(Notification.objects.filter(store=self.store).count(), 0)
