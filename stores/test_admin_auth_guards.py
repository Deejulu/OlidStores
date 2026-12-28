"""Regression tests ensuring every platform admin route requires superuser auth."""

from django.test import Client, TestCase, override_settings
from django.urls import reverse

from stores.models import Store, StoreStatus
from stores.urls_admin import admin_patterns


@override_settings(VENDOR_MODE=True)
class AdminRouteAuthGuardsTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.store = Store.objects.create(
            name='Guard Test Shop',
            slug='guard-test-shop',
            status=StoreStatus.ACTIVE,
        )

    def test_anonymous_cannot_access_store_edit(self):
        url = reverse('stores_admin:admin_store_edit', kwargs={'store_slug': self.store.slug})
        resp = self.client.post(url, {'bank_name': 'EvilBank', 'account_number': '9999999999'})
        self.assertEqual(resp.status_code, 302)
        self.store.refresh_from_db()
        self.assertNotEqual(self.store.bank_name, 'EvilBank')

    def test_anonymous_cannot_change_or_clear_commission(self):
        from decimal import Decimal
        self.store.commission_override = Decimal('12.50')
        self.store.save(update_fields=['commission_override'])

        url = reverse('stores_admin:admin_store_commission', kwargs={'store_slug': self.store.slug})
        get_resp = self.client.get(url)
        post_resp = self.client.post(url, {'commission_rate': '0'})

        self.assertEqual(get_resp.status_code, 302)
        self.assertEqual(post_resp.status_code, 302)
        self.store.refresh_from_db()
        self.assertEqual(self.store.commission_override, Decimal('12.50'))

    def test_anonymous_cannot_trigger_setup_payout(self):
        url = reverse('stores_admin:admin_setup_payout', kwargs={'store_slug': self.store.slug})
        get_resp = self.client.get(url)
        post_resp = self.client.post(url)
        self.assertEqual(get_resp.status_code, 302)
        self.assertEqual(post_resp.status_code, 302)

    def test_all_admin_routes_reject_anonymous(self):
        for pattern in admin_patterns:
            name = pattern.name
            if not name or name == 'admin_overview':
                continue
            route = str(pattern.pattern)
            kwargs = {}
            if '<slug:store_slug>' in route:
                kwargs['store_slug'] = self.store.slug
            if '<int:owner_id>' in route:
                kwargs['owner_id'] = 1
            if '<int:user_id>' in route:
                kwargs['user_id'] = 1
            if '<int:order_id>' in route:
                kwargs['order_id'] = 1
            if '<int:event_id>' in route:
                kwargs['event_id'] = 1
            if '<int:conversation_id>' in route:
                kwargs['conversation_id'] = 1
            if '<str:reference>' in route:
                kwargs['reference'] = 'ref-1'
            url = reverse(f'stores_admin:{name}', kwargs=kwargs)
            resp = self.client.get(url)
            self.assertIn(
                resp.status_code,
                (302, 403, 404, 405),
                msg=f'Anonymous GET {url} ({name}) returned {resp.status_code}',
            )
