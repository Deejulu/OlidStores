from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse

from orders.models import Order, OrderItem
from products.models import Category, Product

from .ledger import ledger_for, store_adjustments
from .models import Store, StoreAdjustment, StoreMembership, StoreStatus


@override_settings(VENDOR_MODE=True)
class StoreAdjustmentTests(TestCase):
	def setUp(self):
		user_model = get_user_model()
		self.admin = user_model.objects.create_superuser(
			username='adjustment-admin',
			email='admin@example.test',
			password='password',
		)
		self.vendor = user_model.objects.create_user(
			username='adjustment-vendor',
			password='password',
		)
		self.other_vendor = user_model.objects.create_user(
			username='other-adjustment-vendor',
			password='password',
		)
		self.store = Store.objects.create(
			name='Adjustment Shop',
			slug='adjustment-shop',
			owner=self.vendor,
			status=StoreStatus.ACTIVE,
		)
		self.other_store = Store.objects.create(
			name='Other Adjustment Shop',
			slug='other-adjustment-shop',
			owner=self.other_vendor,
			status=StoreStatus.ACTIVE,
		)
		StoreMembership.objects.create(user=self.vendor, store=self.store)
		StoreMembership.objects.create(user=self.other_vendor, store=self.other_store)
		self.product, self.order = self.make_order(self.store, 'Adjustment Item')
		self.other_product, self.other_order = self.make_order(
			self.other_store, 'Other Item',
		)

	def make_order(self, store, name):
		category = Category.objects.create(store=store, name=f'{name} category')
		product = Product.objects.create(
			store=store,
			name=name,
			description='Test product',
			price=Decimal('100.00'),
			category=category,
			stock=10,
		)
		order = Order.objects.create(
			store=store,
			full_name='Buyer',
			phone='0700000000',
			delivery_address='Test address',
			total=Decimal('100.00'),
			status='Completed',
		)
		OrderItem.objects.create(
			order=order,
			product=product,
			quantity=1,
			price=Decimal('100.00'),
		)
		return product, order

	def make_adjustment(self, store=None, order=None, **kwargs):
		values = {
			'store': store or self.store,
			'order': order or self.order,
			'amount': Decimal('150.00'),
			'reason': 'Manual chargeback entry',
			'actor': self.admin,
		}
		values.update(kwargs)
		return StoreAdjustment.objects.create(**values)

	def test_positive_adjustment_reduces_balance_and_can_make_it_negative(self):
		self.make_adjustment()

		summary = ledger_for(self.store, commission_rate=Decimal('0.00'))
		self.assertEqual(store_adjustments(self.store), Decimal('150.00'))
		self.assertEqual(summary.gross_goods, Decimal('100.00'))
		self.assertEqual(summary.net_owed, Decimal('-50.00'))
		self.assertEqual(summary.outstanding, Decimal('-50.00'))

	def test_adjustment_cannot_be_attached_to_another_shops_order(self):
		with self.assertRaises(ValidationError):
			self.make_adjustment(order=self.other_order)

	def test_adjustments_are_append_only(self):
		adjustment = self.make_adjustment()
		adjustment.reason = 'Changed after recording'
		with self.assertRaises(ValidationError):
			adjustment.save()
		with self.assertRaises(ValidationError):
			adjustment.delete()
		with self.assertRaises(TypeError):
			StoreAdjustment.objects.filter(pk=adjustment.pk).update(reason='Changed')
		with self.assertRaises(TypeError):
			StoreAdjustment.objects.filter(pk=adjustment.pk).delete()

	def test_database_rejects_nonpositive_adjustment_amounts(self):
		for amount in (Decimal('0.00'), Decimal('-1.00')):
			with self.subTest(amount=amount):
				with self.assertRaises(IntegrityError), transaction.atomic():
					StoreAdjustment.objects.bulk_create([StoreAdjustment(
						store=self.store,
						order=self.order,
						amount=amount,
						reason='Invalid amount',
						actor=self.admin,
					)])

	def test_admin_can_record_adjustment_but_it_does_not_issue_a_refund(self):
		self.client.force_login(self.admin)
		url = f'{reverse("stores_admin:admin_adjustments")}?store={self.store.slug}'
		response = self.client.post(url, {
			'order': self.order.pk,
			'amount': '125.00',
			'reason': 'Customer refund handled separately',
			'external_reference': 'PAYSTACK-REF-123',
		})
		self.assertRedirects(response, url)
		adjustment = StoreAdjustment.objects.get()
		self.assertEqual(adjustment.actor, self.admin)
		self.assertEqual(adjustment.store, self.store)
		self.assertEqual(adjustment.external_reference, 'PAYSTACK-REF-123')
		self.assertEqual(
			ledger_for(self.store, commission_rate=Decimal('0.00')).outstanding,
			Decimal('-25.00'),
		)

	def test_admin_form_rejects_an_order_from_another_shop(self):
		self.client.force_login(self.admin)
		url = f'{reverse("stores_admin:admin_adjustments")}?store={self.store.slug}'
		response = self.client.post(url, {
			'order': self.other_order.pk,
			'amount': '25.00',
			'reason': 'Wrong shop',
			'external_reference': '',
		})
		self.assertEqual(response.status_code, 200)
		self.assertFalse(StoreAdjustment.objects.exists())

	def test_vendor_sees_only_own_itemised_adjustments(self):
		self.make_adjustment(reason='This shop adjustment')
		self.make_adjustment(
			store=self.other_store,
			order=self.other_order,
			reason='Other shop private adjustment',
		)
		self.client.force_login(self.vendor)
		response = self.client.get(reverse('stores_vendor:adjustments'))
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, 'This shop adjustment')
		self.assertNotContains(response, 'Other shop private adjustment')

	def test_non_superuser_cannot_record_platform_adjustment(self):
		self.client.force_login(self.vendor)
		response = self.client.get(reverse('stores_admin:admin_adjustments'))
		self.assertEqual(response.status_code, 302)
		self.assertFalse(StoreAdjustment.objects.exists())
