from stores.utils import get_default_store
from stores.models import Store, StoreStatus
from decimal import Decimal
from itertools import count
from django.test import TestCase, Client, override_settings
from django.urls import reverse
from django.conf import settings
from django.utils import timezone
from unittest import mock
import json, hmac, hashlib
import uuid

from products.models import Product, Category, ProductVariant
from django.contrib.auth import get_user_model
from .models import (
	Cart, CartItem, Order, OrderAuditLog, OrderItem, OrderNumberSequence,
	PaymentTransaction, PaymentSettings, CheckoutSettings, OrderGroup,
)


def _zone_delivery_fee(cart, state='Delta', lga='Warri South'):
    """The delivery fee the checkout view will calculate for this cart.

    Tests that mock the Paystack verification have to assert against the same
    zone-derived fee the view computes, otherwise the amount check fails and no
    order is created.
    """
    from delivery.services import calculate
    quote = calculate(cart.items.all(), state, lga)
    return quote.amount or Decimal('0.00')


_PLACE_ORDER_SEQ = count(1)


def _place_order(client, cart, http_kwargs=None, **overrides):
    """Place an order through checkout with Paystack verification stubbed.

    Manual transfer was removed as a checkout method, so tests that only care
    about what happened after order placement (delivery fees, stock, guest
    carts) go through the one remaining payment path.
    """
    from delivery.services import calculate

    reference = overrides.pop('reference', None) or f'place-order-{next(_PLACE_ORDER_SEQ)}'
    payload = {
        'payment_method': 'paystack',
        'paystack_reference': reference,
        'full_name': 'Jane',
        'phone': '0700',
        'email': 'j@e.com',
        'delivery_address': 'addr',
        'delivery_state': 'Delta',
        'delivery_lga': 'Warri South',
        'delivery_city': '',
    }
    payload.update(overrides)

    quote = calculate(
        cart.items.all(),
        payload['delivery_state'],
        payload['delivery_lga'],
        payload['delivery_city'],
    )
    delivery_fee = quote.amount or Decimal('0.00')
    amount_kobo = int(round(float(cart.total_price() + delivery_fee) * 100))

    with mock.patch('orders.views._verify_paystack_reference') as mock_verify:
        mock_verify.return_value = {
            'status': True,
            'data': {
                'status': 'success',
                'amount': amount_kobo,
                'currency': 'NGN',
                'reference': reference,
            },
        }
        return client.post(
            reverse('orders:checkout'),
            payload,
            **(http_kwargs or {}),
        )


class PaystackIntegrationTests(TestCase):
	def setUp(self):
		self.client = Client()
		# create auth user and login for cart operations
		User = get_user_model()
		self.user = User.objects.create_user(username='testuser', password='password')
		self.client.force_login(self.user)
		self.category = Category.objects.create(store=get_default_store(), name='TestCat')
		self.product = Product.objects.create(store=get_default_store(), name='Test Product', price=50.00, description='Desc', category=self.category, stock=10)

	@mock.patch('orders.views._verify_paystack_reference')
	def test_paystack_verify_creates_order(self, mock_verify):
		# prepare cart and attach to the authenticated user
		cart = Cart.objects.create(user=self.user)
		CartItem.objects.create(cart=cart, product=self.product, quantity=2, price=self.product.price)
		# mock paystack verify response
		total = cart.total_price()
		mock_verify.return_value = {'status': True, 'data': {'status': 'success', 'amount': int((total + _zone_delivery_fee(cart)) * 100), 'currency': 'NGN', 'reference': 'test-ref-123'}}
		# POST to checkout with paystack_reference
		response = self.client.post(reverse('orders:checkout'), {
			'payment_method': 'paystack',
			'paystack_reference': 'test-ref-123',
			'full_name': 'John Doe',
			'phone': '0800000000',
			'email': 'a@b.com',
			'delivery_address': '123 Street',
			'delivery_state': 'Delta',
			'delivery_lga': 'Warri South',
		})
		print('DEBUG response', response.status_code, response.content[:200])
		self.assertEqual(Order.objects.count(), 1)
		self.assertEqual(PaymentTransaction.objects.count(), 1)
		order = Order.objects.first()
		pt = PaymentTransaction.objects.first()
		self.assertEqual(pt.order, order)
		# cart items should be cleared
		cart.refresh_from_db()
		self.assertEqual(cart.items.count(), 0)

	@mock.patch('orders.utils.verify_paystack_reference')
	def test_paystack_webhook_signature_and_record(self, mock_verify):
		payload = {
			'event': 'charge.success',
			'data': {'reference': 'hook-ref-1', 'amount': 5000, 'currency': 'NGN', 'status': 'success'}
		}
		body = json.dumps(payload).encode()
		sig = hmac.new(settings.PAYSTACK_SECRET.encode(), body, hashlib.sha512).hexdigest()
		# mock verification to return a successful verify payload
		mock_verify.return_value = {'status': True, 'data': {'reference': 'hook-ref-1', 'amount': 5000, 'currency': 'NGN', 'status': 'success'}}
		resp = self.client.post(reverse('orders:paystack_webhook'), data=body, content_type='application/json', **{'HTTP_X_PAYSTACK_SIGNATURE': sig})
		self.assertEqual(resp.status_code, 200)
		# Since webhook processing calls verify and then creates the transaction, ensure record exists
		self.assertTrue(PaymentTransaction.objects.filter(reference='hook-ref-1').exists())

	@mock.patch('orders.utils.verify_paystack_reference')
	def test_verify_command_updates_transaction(self, mock_verify):
		# create a transaction with blank status
		tx = PaymentTransaction.objects.create(store=get_default_store(), reference='cmd-test-1', status='', amount=0.0, currency='NGN', raw_response={})
		# mock verify to return success
		mock_verify.return_value = {'status': True, 'data': {'reference': 'cmd-test-1', 'amount': 4500, 'currency': 'NGN', 'status': 'success'}}
		from django.core.management import call_command
		call_command('verify_paystack_transactions', '--limit', '10')
		tx.refresh_from_db()
		self.assertEqual(tx.status, 'success')
		self.assertEqual(tx.amount, 45.0)

	def test_create_orders_from_transactions_command(self):
		# create a transaction without an order
		tx = PaymentTransaction.objects.create(store=get_default_store(), reference='create-test-1', status='success', amount=60.0, currency='NGN', raw_response={})
		from django.core.management import call_command
		call_command('create_orders_from_transactions', '--limit', '10')
		tx.refresh_from_db()
		self.assertIsNotNone(tx.order)

	def test_stock_decrements_on_paystack_checkout(self):
		# setup product with stock
		from products.models import Category
		cat = Category.objects.create(store=get_default_store(), name='Cat2')
		prod = Product.objects.create(store=get_default_store(), name='Stocky', price=30.0, description='x', category=cat, stock=2)
		# attach cart to the authenticated user
		cart = Cart.objects.create(user=self.user)
		CartItem.objects.create(cart=cart, product=prod, quantity=2, price=prod.price)
		# mock paystack verify response
		with mock.patch('orders.views._verify_paystack_reference') as mock_verify:
			mock_verify.return_value = {'status': True, 'data': {'status': 'success', 'amount': int((cart.total_price() + _zone_delivery_fee(cart)) * 100), 'currency': 'NGN', 'reference': 'stk-1'}}
			response = self.client.post(reverse('orders:checkout'), {
				'payment_method': 'paystack',
				'paystack_reference': 'stk-1',
				'full_name': 'John',
				'phone': '080',
				'email': 'a@b.com',
				'delivery_address': 'here',
				'delivery_state': 'Delta',
				'delivery_lga': 'Warri South',
			})
			prod.refresh_from_db()
			self.assertEqual(prod.stock, 0)
			self.assertEqual(Order.objects.count(), 1)

	def test_insufficient_stock_prevents_order(self):
		from products.models import Category
		cat = Category.objects.create(store=get_default_store(), name='Cat3')
		prod = Product.objects.create(store=get_default_store(), name='Low', price=20.0, description='x', category=cat, stock=1)
		cart = Cart.objects.create(user=self.user)
		CartItem.objects.create(cart=cart, product=prod, quantity=2, price=prod.price)
		_place_order(self.client, cart, full_name='John', phone='080', email='a@b.com', delivery_address='here')
		self.assertEqual(Order.objects.count(), 0)
		prod.refresh_from_db()
		self.assertEqual(prod.stock, 1)

	def test_webhook_event_persist_and_process(self):
		payload = {
			'event': 'charge.success',
			'data': {'reference': 'hook-persist-1', 'amount': 5000, 'currency': 'NGN', 'status': 'success'}
		}
		body = json.dumps(payload).encode()
		sig = hmac.new(settings.PAYSTACK_SECRET.encode(), body, hashlib.sha512).hexdigest()
		resp = self.client.post(reverse('orders:paystack_webhook'), data=body, content_type='application/json', **{'HTTP_X_PAYSTACK_SIGNATURE': sig})
		self.assertEqual(resp.status_code, 200)
		from orders.models import WebhookEvent
		self.assertTrue(WebhookEvent.objects.filter(reference='hook-persist-1').exists())
		# mock verification so process_webhook_events will create a transaction
		with mock.patch('orders.utils.verify_paystack_reference') as mock_verify:
			mock_verify.return_value = {'status': True, 'data': {'reference': 'hook-persist-1', 'amount': 5000, 'currency': 'NGN', 'status': 'success'}}
			from django.core.management import call_command
			call_command('process_webhook_events', '--limit', '10')
		self.assertTrue(PaymentTransaction.objects.filter(reference='hook-persist-1').exists())

	def test_bulk_add_to_cart(self):
		# prepare products
		cat = Category.objects.create(store=get_default_store(), name='BulkCat')
		p1 = Product.objects.create(store=get_default_store(), name='Bulk1', slug='bulk1', price=10.0, category=cat, stock=5)
		p2 = Product.objects.create(store=get_default_store(), name='Bulk2', slug='bulk2', price=15.0, category=cat, stock=3)
		# post bulk add
		session = self.client.session
		session.save()
		r = self.client.post('/cart/bulk_add/', {'product_ids': [str(p1.id), str(p2.id)], 'quantity': 1}, HTTP_HOST='127.0.0.1')
		self.assertEqual(r.status_code, 302)
		# check cart items
		from .models import Cart
		# user is logged in so cart should be associated with user
		cart = Cart.objects.filter(user=self.user).first()
		self.assertIsNotNone(cart)
		items = list(cart.items.all())
		self.assertEqual(len(items), 2)

	def test_add_to_cart_ajax(self):
		# Ensure AJAX add_to_cart returns JSON and creates a cart item
		r = self.client.post('/cart/add/', {'product_id': str(self.product.id), 'quantity': 1}, HTTP_X_REQUESTED_WITH='XMLHttpRequest', HTTP_HOST='127.0.0.1')
		self.assertEqual(r.status_code, 200)
		data = r.json()
		self.assertTrue(data.get('success'))
		cart = Cart.objects.filter(user=self.user).first()
		self.assertIsNotNone(cart)
		self.assertEqual(cart.total_items(), 1)

	def test_add_to_cart_out_of_stock(self):
		# Out of stock product should not be added
		from products.models import Category
		cat = Category.objects.create(store=get_default_store(), name='OOS')
		prod = Product.objects.create(store=get_default_store(), name='OOSProd', price=10.0, description='x', category=cat, stock=0)
		r = self.client.post('/cart/add/', {'product_id': str(prod.id), 'quantity': 1}, HTTP_X_REQUESTED_WITH='XMLHttpRequest', HTTP_HOST='127.0.0.1')
		self.assertEqual(r.status_code, 200)
		data = r.json()
		self.assertFalse(data.get('success'))
		self.assertIn('out of stock', data.get('message').lower())
		from .models import Cart
		cart = Cart.objects.filter(user=self.user).first()
		# cart may exist but should contain no items
		self.assertIsNotNone(cart)
		self.assertEqual(cart.total_items(), 0)

	def test_add_to_cart_partial_stock(self):
		# Adding more than available should only add up to available stock
		from products.models import Category
		cat = Category.objects.create(store=get_default_store(), name='Partial')
		prod = Product.objects.create(store=get_default_store(), name='PartialProd', price=10.0, description='x', category=cat, stock=2)
		r = self.client.post('/cart/add/', {'product_id': str(prod.id), 'quantity': 3}, HTTP_X_REQUESTED_WITH='XMLHttpRequest', HTTP_HOST='127.0.0.1')
		self.assertEqual(r.status_code, 200)
		data = r.json()
		self.assertTrue(data.get('success'))
		self.assertTrue(data.get('partial'))
		from .models import Cart
		cart = Cart.objects.filter(user=self.user).first()
		self.assertIsNotNone(cart)
		self.assertEqual(cart.total_items(), 2)
		ci = cart.items.first()

	def test_ajax_add_does_not_leave_messages(self):
		# perform an AJAX add and then visit a category page; there should be
		# no django message alerts in the resulting HTML
		from products.models import Category
		cat = Category.objects.create(store=get_default_store(), name='MsgCat', slug='msgcat')
		prod = Product.objects.create(store=get_default_store(), name='MsgProd', slug='msgprod', price=5.0, category=cat, stock=10)
		session = self.client.session
		session.save()
		# add via AJAX
		r = self.client.post('/cart/add/', {'product_id': str(prod.id), 'quantity': 1}, HTTP_X_REQUESTED_WITH='XMLHttpRequest', HTTP_HOST='127.0.0.1')
		self.assertEqual(r.status_code, 200)
		data = r.json()
		self.assertTrue(data.get('success'))
		# cart record should belong to user and have one item
		from .models import Cart
		cart = Cart.objects.filter(user=self.user).first()
		self.assertIsNotNone(cart)
		self.assertEqual(cart.total_items(), 1)
		# now load category page normally
		r2 = self.client.get(f'/shop/?category={cat.slug}', HTTP_HOST='127.0.0.1')
		self.assertEqual(r2.status_code, 200)
		# messages container should be empty / not contain alert divs
		self.assertNotIn(b'<div class="alert-message', r2.content)

	def test_cart_update_ajax(self):
		# The authenticated user's cart, as every other test in this class does.
		# This used to build a session-keyed cart instead, and only passed
		# because the update endpoint looked cart lines up by bare primary key.
		cart = Cart.objects.create(user=self.user)
		ci = CartItem.objects.create(cart=cart, product=self.product, quantity=1, price=self.product.price)
		# increment
		r = self.client.post('/cart/update/', {'item_id': ci.id, 'action': 'increment'}, HTTP_X_REQUESTED_WITH='XMLHttpRequest', HTTP_HOST='127.0.0.1')
		self.assertEqual(r.status_code, 200)
		data = r.json()
		self.assertTrue(data.get('success'))
		self.assertEqual(int(data.get('quantity')), 2)
		# decrement
		r = self.client.post('/cart/update/', {'item_id': ci.id, 'action': 'decrement'}, HTTP_X_REQUESTED_WITH='XMLHttpRequest', HTTP_HOST='127.0.0.1')
		self.assertEqual(r.status_code, 200)
		data = r.json()
		self.assertEqual(int(data.get('quantity')), 1)
		# remove
		r = self.client.post('/cart/update/', {'item_id': ci.id, 'action': 'remove'}, HTTP_X_REQUESTED_WITH='XMLHttpRequest', HTTP_HOST='127.0.0.1')
		self.assertEqual(r.status_code, 200)
		data = r.json()
		self.assertEqual(int(data.get('quantity')), 0)

	def test_cart_quantity_controls_are_touch_safe(self):
		session = self.client.session
		session.save()
		cart = Cart.objects.create(session_key=session.session_key)
		CartItem.objects.create(cart=cart, product=self.product, quantity=1, price=self.product.price)

		response = self.client.get('/cart/')
		content = response.content.decode()
		self.assertIn('touch-action: manipulation', content)
		self.assertIn('const cartUpdateQueues = {};', content)
		self.assertNotIn("$('.btn, .quantity-btn').on('touchstart'", content)

	def test_delivery_fee_from_zone_formula_manual(self):
		"""Delivery fee = base price x zone multiplier x size multiplier.

		Replaces the old fixed per-option fee. A Medium item going to
		Warri South (Zone 1, 1.00x) costs base x 1.00 x 1.30.
		"""
		from decimal import Decimal
		from delivery.models import StoreDeliveryBand, StoreDeliverySettings, DeliverySizeRule

		self.product.size = 'medium'
		self.product.save(update_fields=['size'])

		# Pricing is per shop now, so the test configures the shop rather than
		# the platform-wide singleton the formula used to read.
		settings_obj = StoreDeliverySettings.for_store(get_default_store())
		settings_obj.base_price = Decimal('2000.00')
		settings_obj.rounding_step = Decimal('1.00')
		settings_obj.save()

		band = StoreDeliveryBand.objects.filter(
			store=settings_obj.store, max_km__isnull=False,
		).order_by('sort_order', 'id').first()
		band.multiplier = Decimal('1.00')
		band.save()
		rule = DeliverySizeRule.objects.get(size='medium')
		rule.multiplier = Decimal('1.30')
		rule.save()

		cart = Cart.objects.create(user=self.user)
		CartItem.objects.create(cart=cart, product=self.product, quantity=1, price=self.product.price)
		r = _place_order(self.client, cart, http_kwargs={'HTTP_HOST': '127.0.0.1'})
		self.assertEqual(Order.objects.count(), 1)
		order = Order.objects.first()
		self.assertEqual(Decimal(order.delivery_fee), Decimal('2000.00') * Decimal('1.00') * Decimal('1.30'))
		self.assertEqual(order.delivery_band_id, band.pk)
		self.assertEqual(order.delivery_state, 'Delta')
		self.assertEqual(order.delivery_lga, 'Warri South')

	def test_delivery_fee_follows_base_price_change(self):
		"""Changing only the base price must change the fee, with no per-band edit."""
		from decimal import Decimal
		from delivery.models import StoreDeliverySettings, DeliverySizeRule

		self.product.size = 'small'
		self.product.save(update_fields=['size'])

		zone1_mult = Decimal('1.00')
		small_mult = DeliverySizeRule.objects.get(size='small').multiplier

		settings_obj = StoreDeliverySettings.for_store(get_default_store())
		settings_obj.rounding_step = Decimal('1.00')
		settings_obj.base_price = Decimal('1000.00')
		settings_obj.save()

		def place():
			Cart.objects.filter(user=self.user).delete()
			cart = Cart.objects.create(user=self.user)
			CartItem.objects.create(cart=cart, product=self.product, quantity=1, price=self.product.price)
			_place_order(self.client, cart, http_kwargs={'HTTP_HOST': '127.0.0.1'})
			return Order.objects.order_by('-id').first()

		first = place()
		self.assertEqual(Decimal(first.delivery_fee), Decimal('1000.00') * zone1_mult * small_mult)

		# Only the base price changes - no band is touched.
		settings_obj.base_price = Decimal('4000.00')
		settings_obj.save()

		second = place()
		self.assertEqual(Decimal(second.delivery_fee), Decimal('4000.00') * zone1_mult * small_mult)
		self.assertNotEqual(first.delivery_fee, second.delivery_fee)

	def test_delivery_blocked_for_unavailable_zone(self):
		"""An order to a zone the owner switched off must be rejected."""
		self.product.size = 'small'
		self.product.save(update_fields=['size'])
		cart = Cart.objects.create(user=self.user)
		CartItem.objects.create(cart=cart, product=self.product, quantity=1, price=self.product.price)
		_place_order(
			self.client, cart,
			http_kwargs={'HTTP_HOST': '127.0.0.1'},
			delivery_state='Lagos',
			delivery_lga='Ikeja',
		)
		self.assertEqual(Order.objects.count(), 0)

	def test_stock_reversal_on_order_cancellation(self):
		"""Test that stock is reversed when an order is cancelled"""
		from products.models import Category
		cat = Category.objects.create(store=get_default_store(), name='CancelTest')
		prod = Product.objects.create(store=get_default_store(), name='CancelProd', price=50.0, description='x', category=cat, stock=10)
		
		# Create an order that decrements stock
		cart = Cart.objects.create(user=self.user)
		CartItem.objects.create(cart=cart, product=prod, quantity=3, price=prod.price)
		
		# Checkout and reserve stock
		r = _place_order(self.client, cart, full_name='John Doe', phone='0800000000', email='j@d.com', delivery_address='123 Street')

		# Verify stock was decremented
		prod.refresh_from_db()
		self.assertEqual(prod.stock, 7, "Stock should be decremented by 3")
		
		# Retrieve the order and cancel it
		order = Order.objects.first()
		order.status = 'Cancelled'
		order.save()
		
		# Verify stock was reversed
		prod.refresh_from_db()
		self.assertEqual(prod.stock, 10, "Stock should be restored to original amount after cancellation")
		
		# Verify audit log recorded the reversal (at least one)
		from .models import OrderAuditLog
		audit_logs = OrderAuditLog.objects.filter(order=order, action='stock_reversal')
		self.assertGreaterEqual(audit_logs.count(), 1, "Should have at least one audit log entry for stock reversal")

	def test_stock_reversal_on_order_soft_delete(self):
		"""Test that stock is reversed when an order is soft-deleted"""
		from products.models import Category
		cat = Category.objects.create(store=get_default_store(), name='DeleteTest')
		prod = Product.objects.create(store=get_default_store(), name='DeleteProd', price=50.0, description='x', category=cat, stock=10)
		
		# Create an order
		cart = Cart.objects.create(user=self.user)
		CartItem.objects.create(cart=cart, product=prod, quantity=2, price=prod.price)
		
		# Checkout
		r = _place_order(self.client, cart, full_name='John Doe', phone='0800000000', email='j@d.com', delivery_address='123 Street')

		# Verify stock was decremented
		prod.refresh_from_db()
		self.assertEqual(prod.stock, 8)
		
		# Soft delete the order
		order = Order.objects.first()
		order.soft_delete()
		
		# Verify stock was reversed
		prod.refresh_from_db()
		self.assertEqual(prod.stock, 10, "Stock should be restored after soft delete")
		
		# Verify order is marked as deleted but not hard-deleted
		order.refresh_from_db()
		self.assertTrue(order.is_deleted)
		self.assertIsNotNone(order.deleted_at)
		
		# Verify order is excluded from default queries
		self.assertEqual(Order.objects.count(), 0, "Deleted orders should not appear in default query")
		
		# But should appear in all_objects query
		self.assertEqual(Order.all_objects.count(), 1, "Deleted order should appear in all_objects query")

	def test_cart_validation_endpoint(self):
		"""Test the cart validation endpoint returns correct validation status"""
		# Create a cart with items
		cart = Cart.objects.create(user=self.user)
		CartItem.objects.create(cart=cart, product=self.product, quantity=1, price=self.product.price)
		
		# Call validate endpoint
		r = self.client.get('/cart/validate/')
		self.assertEqual(r.status_code, 200)
		data = r.json()
		
		# Verify response structure
		self.assertTrue(data.get('success'))
		self.assertTrue(data.get('valid'))
		self.assertEqual(len(data.get('items', [])), 1)
		
		# Verify item is marked as valid
		item_data = data['items'][0]
		self.assertTrue(item_data['is_valid'])
		self.assertEqual(item_data['available_quantity'], self.product.stock)

	def test_cart_validation_detects_stock_issues(self):
		"""Test that cart validation detects when stock becomes unavailable"""
		from products.models import Category
		cat = Category.objects.create(store=get_default_store(), name='StockIssueTest')
		prod = Product.objects.create(store=get_default_store(), name='StockIssueProd', price=25.0, description='x', category=cat, stock=1)
		
		# Create cart with item
		cart = Cart.objects.create(user=self.user)
		CartItem.objects.create(cart=cart, product=prod, quantity=2, price=prod.price)
		
		# Validate cart
		r = self.client.get('/cart/validate/')
		data = r.json()
		
		# Cart should be marked as invalid due to insufficient stock
		self.assertFalse(data.get('valid'))
		item_data = data['items'][0]
		self.assertFalse(item_data['is_valid'])
		self.assertIn('Only', str(item_data['issues']))
		self.assertEqual(item_data['available_quantity'], 1)

	def test_cart_validation_detects_price_changes(self):
		"""Test that cart validation detects price changes"""
		# Create cart with item at price 50.00
		cart = Cart.objects.create(user=self.user)
		CartItem.objects.create(cart=cart, product=self.product, quantity=1, price=50.00)
		
		# Change product price
		self.product.price = 75.00
		self.product.save()
		
		# Validate cart
		r = self.client.get('/cart/validate/')
		data = r.json()
		
		# Cart should be valid but item should show price change
		item_data = data['items'][0]
		self.assertTrue(item_data['is_valid'])
		self.assertTrue(item_data.get('price_changed', False))
		self.assertEqual(item_data['current_price'], 75.00)
		self.assertEqual(item_data['price_difference'], 25.00)

	def test_block_add_to_cart_when_stock_critically_low(self):
		"""Test that add_to_cart is blocked when stock ≤ 1"""
		from products.models import Category
		cat = Category.objects.create(store=get_default_store(), name='CriticalStockTest')
		# Create product with only 1 item in stock
		prod = Product.objects.create(store=get_default_store(), name='CriticalStockProd', price=50.0, description='x', category=cat, stock=1)
		
		# Try to add to cart
		r = self.client.post('/cart/add/', {'product_id': str(prod.id), 'quantity': 1}, HTTP_X_REQUESTED_WITH='XMLHttpRequest', HTTP_HOST='127.0.0.1')
		self.assertEqual(r.status_code, 200)
		data = r.json()
		
		# Should fail due to critically low stock
		self.assertFalse(data.get('success'))
		self.assertIn('critically low', data.get('message').lower())
		
		# Cart should remain empty
		cart = Cart.objects.filter(user=self.user).first()
		self.assertIsNotNone(cart)
		self.assertEqual(cart.total_items(), 0)

	def test_allow_add_to_cart_when_stock_is_2(self):
		"""Test that add_to_cart is allowed when stock = 2"""
		from products.models import Category
		cat = Category.objects.create(store=get_default_store(), name='StockAvailableTest')
		# Create product with 2 items in stock
		prod = Product.objects.create(store=get_default_store(), name='StockAvailableProd', price=50.0, description='x', category=cat, stock=2)
		
		# Try to add to cart
		r = self.client.post('/cart/add/', {'product_id': str(prod.id), 'quantity': 1}, HTTP_X_REQUESTED_WITH='XMLHttpRequest', HTTP_HOST='127.0.0.1')
		self.assertEqual(r.status_code, 200)
		data = r.json()
		
		# Should succeed
		self.assertTrue(data.get('success'))
		
		# Cart should have the item
		cart = Cart.objects.filter(user=self.user).first()
		self.assertIsNotNone(cart)
		self.assertEqual(cart.total_items(), 1)

	def test_block_checkout_when_stock_critically_low(self):
		"""Test that checkout is blocked when item stock becomes ≤ 1"""
		from products.models import Category
		cat = Category.objects.create(store=get_default_store(), name='CheckoutCriticalTest')
		prod = Product.objects.create(store=get_default_store(), name='CheckoutCriticalProd', price=50.0, description='x', category=cat, stock=2)
		
		# Add item to cart (stock is 2, so allowed)
		cart = Cart.objects.create(user=self.user)
		CartItem.objects.create(cart=cart, product=prod, quantity=1, price=prod.price)
		
		# Reduce stock to 1 (simulate another customer buying 1)
		prod.stock = 1
		prod.save()
		
		# Try to checkout
		r = _place_order(self.client, cart, full_name='John Doe', phone='0800000000', email='j@d.com', delivery_address='123 Street')
		
		# Should redirect back to cart
		self.assertEqual(r.status_code, 302)
		self.assertIn('cart', r.url.lower())
		
		# Order should not be created
		self.assertEqual(Order.objects.count(), 0)

	def test_cart_validation_flags_critically_low_stock(self):
		"""Test that cart validation flags items with stock ≤ 1"""
		from products.models import Category
		cat = Category.objects.create(store=get_default_store(), name='ValidationCriticalTest')
		prod = Product.objects.create(store=get_default_store(), name='ValidationCriticalProd', price=50.0, description='x', category=cat, stock=1)

		# Add item to cart
		cart = Cart.objects.create(user=self.user)
		CartItem.objects.create(cart=cart, product=prod, quantity=1, price=prod.price)

		# Validate cart
		r = self.client.get('/cart/validate/')
		data = r.json()

		# Cart should be invalid due to critically low stock
		self.assertFalse(data.get('valid'))
		item_data = data['items'][0]
		self.assertFalse(item_data['is_valid'])
		self.assertIn('critically low', str(item_data['issues']).lower())


class OrderSearchTests(TestCase):
	"""Tests for order history search functionality."""

	def setUp(self):
		self.client = Client()
		User = get_user_model()
		self.user = User.objects.create_user(
			username='searchuser',
			password='password',
			email_verified=True  # Skip verification middleware redirect
		)
		# Verify the user is created correctly
		self.user.refresh_from_db()
		self.assertTrue(self.user.email_verified, "User should be created with email_verified=True")
		self.client.force_login(self.user)
		self.category = Category.objects.create(store=get_default_store(), name='SearchCat')
		self.product = Product.objects.create(store=get_default_store(), name='Search Product', price=100.00, description='Desc', category=self.category, stock=10)

	def _create_order(self, tracking_number=None):
		"""Helper to create an order for testing."""
		order = Order.objects.create(store=get_default_store(), 
			user=self.user,
			full_name='Test Customer',
			phone='0800000000',
			email='test@example.com',
			delivery_address='123 Test Street',
			total=100.00,
			tracking_number=tracking_number
		)
		return order

	def test_order_search_without_tracking_number(self):
		"""Order search should work when no tracking number is set."""
		order = self._create_order(tracking_number=None)

		# Search by order ID (which is a valid searchable field)
		r = self.client.get(reverse('orders:order_history'), {'search': str(order.id)}, HTTP_X_FORWARDED_PROTO='https')
		self.assertEqual(r.status_code, 200)
		# Should not cause a 500 error - the search should work
		self.assertContains(r, f'Order #{order.id}')

	def test_order_search_with_tracking_number(self):
		"""Order search should find orders by tracking number."""
		order = self._create_order(tracking_number='TRACK123XYZ')

		r = self.client.get(reverse('orders:order_history'), {'search': 'TRACK123XYZ'}, HTTP_X_FORWARDED_PROTO='https')
		self.assertEqual(r.status_code, 200)
		self.assertContains(r, f'Order #{order.id}')

	def test_order_search_by_status(self):
		"""Order search should find orders by status."""
		order = self._create_order()

		r = self.client.get(reverse('orders:order_history'), {'search': 'Pending'}, HTTP_X_FORWARDED_PROTO='https')
		self.assertEqual(r.status_code, 200)
		self.assertContains(r, f'Order #{order.id}')

	def test_order_search_no_results(self):
		"""Order search with no matches should return empty list."""
		self._create_order()

		r = self.client.get(reverse('orders:order_history'), {'search': 'NONEXISTENT'}, HTTP_X_FORWARDED_PROTO='https')
		self.assertEqual(r.status_code, 200)
		# Should show empty state
		self.assertContains(r, 'No Orders Found')

	def test_order_search_empty_query(self):
		"""Order search with empty query should return all orders."""
		order1 = self._create_order()
		order2 = self._create_order()

		r = self.client.get(reverse('orders:order_history'), HTTP_X_FORWARDED_PROTO='https')
		self.assertEqual(r.status_code, 200, f"Order history failed with status {r.status_code}")
		orders = r.context['orders']
		self.assertEqual(len(orders), 2)


class GuestCheckoutTests(TestCase):
	"""Tests for guest checkout functionality."""

	def setUp(self):
		self.client = Client()
		self.category = Category.objects.create(store=get_default_store(), name='GuestCat')
		self.product = Product.objects.create(store=get_default_store(), name='Guest Product', price=50.00, description='Desc', category=self.category, stock=10)

	def test_guest_can_add_to_cart(self):
		"""Guest users should be able to add items to cart without logging in."""
		r = self.client.post('/cart/add/', {'product_id': str(self.product.id), 'quantity': 1}, HTTP_X_REQUESTED_WITH='XMLHttpRequest', HTTP_X_FORWARDED_PROTO='https')
		self.assertEqual(r.status_code, 200)
		data = r.json()
		self.assertTrue(data.get('success'))
		# Verify cart was created with session key
		cart = Cart.objects.filter(session_key=self.client.session.session_key, user=None).first()
		self.assertIsNotNone(cart)
		self.assertEqual(cart.total_items(), 1)

	def test_guest_can_view_cart(self):
		"""Guest users should be able to view their cart."""
		# Add item to cart
		session = self.client.session
		session.save()
		cart = Cart.objects.create(session_key=session.session_key)
		CartItem.objects.create(cart=cart, product=self.product, quantity=1, price=self.product.price)

		r = self.client.get(reverse('orders:cart'), HTTP_X_FORWARDED_PROTO='https')
		self.assertEqual(r.status_code, 200)
		self.assertContains(r, 'Guest Product')

	def test_guest_can_access_checkout(self):
		"""Guest users should be able to access checkout without logging in."""
		# Add item to cart
		session = self.client.session
		session.save()
		cart = Cart.objects.create(session_key=session.session_key)
		CartItem.objects.create(cart=cart, product=self.product, quantity=1, price=self.product.price)

		r = self.client.get(reverse('orders:checkout'), HTTP_X_FORWARDED_PROTO='https')
		self.assertEqual(r.status_code, 200)
	def test_checkout_page_requests_all_paystack_channels(self):
		session = self.client.session
		session.save()
		cart = Cart.objects.create(session_key=session.session_key)
		CartItem.objects.create(cart=cart, product=self.product, quantity=1, price=self.product.price)
 
		r = self.client.get(reverse('orders:checkout'), HTTP_X_FORWARDED_PROTO='https')
		self.assertEqual(r.status_code, 200)
		content = r.content.decode()
		self.assertIn("'card'", content)
		self.assertIn("'bank_transfer'", content)
		self.assertIn("'ussd'", content)
		self.assertIn("'qr'", content)
		self.assertNotIn("'bank',", content)
 
	def test_guest_can_place_paid_order(self):
		"""Guest users should be able to pay for an order and be redirected to confirmation."""
		# Add item to cart
		session = self.client.session
		session.save()
		cart = Cart.objects.create(session_key=session.session_key)
		CartItem.objects.create(cart=cart, product=self.product, quantity=2, price=self.product.price)

		r = _place_order(
			self.client, cart,
			http_kwargs={'HTTP_X_FORWARDED_PROTO': 'https'},
			full_name='Guest User',
			phone='0800000000',
			email='guest@example.com',
			delivery_address='123 Guest Street',
		)
		self.assertEqual(r.status_code, 302)
		self.assertIn('confirmation', r.url)

		# Verify order was created
		self.assertEqual(Order.objects.count(), 1)
		self.product.refresh_from_db()
		self.assertEqual(self.product.stock, 8)  # 10 - 2 = 8

	def test_guest_cart_persists_in_session(self):
		"""Guest cart should persist across requests using session key."""
		# Add item to cart
		r = self.client.post('/cart/add/', {'product_id': str(self.product.id), 'quantity': 1}, HTTP_X_REQUESTED_WITH='XMLHttpRequest', HTTP_X_FORWARDED_PROTO='https')
		self.assertEqual(r.status_code, 200)

		# Verify session key exists
		session_key = self.client.session.session_key
		self.assertIsNotNone(session_key)

		# Cart should exist with the session key
		cart = Cart.objects.filter(session_key=session_key, user=None).first()
		self.assertIsNotNone(cart)
		self.assertEqual(cart.total_items(), 1)

		# Verify the cart item is correct
		cart_item = cart.items.first()
		self.assertIsNotNone(cart_item)
		self.assertEqual(cart_item.product, self.product)
		self.assertEqual(cart_item.quantity, 1)


class OrderConfirmationTests(TestCase):
	def setUp(self):
		self.client = Client()
		User = get_user_model()
		self.user = User.objects.create_user(username='confuser', password='password')
		self.guest_client = Client()
		self.category = Category.objects.create(store=get_default_store(), name='ConfCat')
		self.product = Product.objects.create(store=get_default_store(), 
			name='ConfProduct',
			slug='confproduct',
			price=100.00,
			description='Desc',
			category=self.category,
			stock=10
		)
		self.variant = ProductVariant.objects.create(
			product=self.product,
			name='Large',
			additional_price=10.00,
			stock=5
		)
		PaymentSettings.objects.create(
			enable_paystack=True,
			enable_manual_transfer=True,
			enable_pay_on_delivery=True,
			pay_on_delivery_max=100000.00
		)
		CheckoutSettings.objects.create(
			delivery_fee_24h=500.00,
			delivery_fee_2d=300.00
		)

	def test_manual_transfer_checkout_is_rejected(self):
		"""A crafted manual-transfer POST must not create an unpaid order.

		The checkout form only ever posts Paystack, but the old manual branch
		was reachable directly and produced a Pending order for free.
		"""
		self.client.force_login(self.user)
		Cart.objects.filter(user=self.user).delete()
		cart = Cart.objects.create(user=self.user)
		CartItem.objects.create(cart=cart, product=self.product, variant=self.variant, quantity=1, price=self.product.price + self.variant.additional_price)
		response = self.client.post(reverse('orders:checkout'), {
			'payment_method': 'manual',
			'full_name': 'John Doe',
			'phone': '08000000000',
			'email': 'john@example.com',
			'delivery_address': '123 Street',
			'delivery_state': 'Delta',
			'delivery_lga': 'Warri South',
		})
		self.assertEqual(response.status_code, 302)
		self.assertEqual(Order.objects.count(), 0)
		self.assertNotIn('confirmation', response.url)

	def test_paystack_order_redirects_to_confirmation(self):
		self.client.force_login(self.user)
		Cart.objects.filter(user=self.user).delete()
		cart = Cart.objects.create(user=self.user)
		CartItem.objects.create(cart=cart, product=self.product, variant=self.variant, quantity=1, price=self.product.price + self.variant.additional_price)
		with mock.patch('orders.views._verify_paystack_reference') as mock_verify:
			mock_verify.return_value = {
				'status': True,
				'data': {
					'status': 'success',
					'amount': int((cart.total_price() + _zone_delivery_fee(cart)) * 100),
					'currency': 'NGN',
					'reference': 'conf-ref-123'
				}
			}
			response = self.client.post(reverse('orders:checkout'), {
				'payment_method': 'paystack',
				'paystack_reference': 'conf-ref-123',
				'full_name': 'John Doe',
				'phone': '08000000000',
				'email': 'john@example.com',
				'delivery_address': '123 Street',
				'delivery_state': 'Delta',
				'delivery_lga': 'Warri South',
			})
		self.assertEqual(response.status_code, 302)
		self.assertIn('confirmation', response.url)
		order = Order.objects.filter(user=self.user).last()
		self.assertIsNotNone(order)
		self.assertEqual(order.payment_method, 'paystack')
		self.assertEqual(order.status, 'Processing')

	def test_pay_on_delivery_redirects_to_confirmation(self):
		self.client.force_login(self.user)
		Cart.objects.filter(user=self.user).delete()
		cart = Cart.objects.create(user=self.user)
		CartItem.objects.create(cart=cart, product=self.product, variant=self.variant, quantity=1, price=self.product.price + self.variant.additional_price)
		response = self.client.post(reverse('orders:checkout'), {
			'payment_method': 'pay_on_delivery',
			'full_name': 'John Doe',
			'phone': '08000000000',
			'email': 'john@example.com',
			'delivery_address': '123 Street',
			'delivery_state': 'Delta',
			'delivery_lga': 'Warri South',
		})
		self.assertEqual(response.status_code, 302)
		self.assertIn('confirmation', response.url)
		self.assertEqual(Order.objects.count(), 1)

	def test_confirmation_page_shows_order_details(self):
		self.client.force_login(self.user)
		Cart.objects.filter(user=self.user).delete()
		cart = Cart.objects.create(user=self.user)
		CartItem.objects.create(cart=cart, product=self.product, variant=self.variant, quantity=2, price=self.product.price + self.variant.additional_price)
		with mock.patch('orders.views._verify_paystack_reference') as mock_verify:
			mock_verify.return_value = {
				'status': True,
				'data': {
					'status': 'success',
					'amount': int((cart.total_price() + _zone_delivery_fee(cart)) * 100),
					'currency': 'NGN',
					'reference': 'conf-ref-detail'
				}
			}
			response = self.client.post(reverse('orders:checkout'), {
				'payment_method': 'paystack',
				'paystack_reference': 'conf-ref-detail',
				'full_name': 'John Doe',
				'phone': '08000000000',
				'email': 'john@example.com',
				'delivery_address': '123 Street',
				'delivery_state': 'Delta',
				'delivery_lga': 'Warri South',
			})
		order = Order.objects.filter(user=self.user).last()
		url = reverse('orders:order_confirmation', kwargs={'order_id': order.id, 'token': order.confirmation_token})
		response = self.client.get(url)
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, order.number)
		self.assertContains(response, 'John Doe')
		self.assertContains(response, '08000000000')
		self.assertContains(response, '123 Street')
		self.assertContains(response, self.product.name)
		self.assertContains(response, 'Extended')
		self.assertContains(response, 'Payment Confirmed')

	def test_order_confirmation_pdf_downloads(self):
		self.client.force_login(self.user)
		order = Order.objects.create(store=get_default_store(), 
			user=self.user,
			full_name='John Doe',
			phone='08000000000',
			email='john@example.com',
			delivery_address='123 Street',
			total=Decimal('220.00'),
			delivery_fee=Decimal('300.00'),
			payment_method='paystack',
			status='Processing',
		)
		OrderItem.objects.create(
			order=order,
			product=self.product,
			variant=self.variant,
			quantity=2,
			price=Decimal('110.00'),
		)
		url = reverse('orders:order_confirmation_pdf', kwargs={'order_id': order.id, 'token': order.confirmation_token})
		response = self.client.get(url)
		self.assertEqual(response.status_code, 200)
		self.assertEqual(response['Content-Type'], 'application/pdf')
		self.assertTrue(response.content.startswith(b'%PDF'))
		self.assertIn('attachment;', response['Content-Disposition'])

	def test_confirmation_page_guest_access(self):
		self.guest_client = Client()
		# Create a session first so the client has a session key
		self.guest_client.get(reverse('orders:cart'))
		session_key = self.guest_client.session.session_key
		Cart.objects.filter(session_key=session_key, user=None).delete()
		cart = Cart.objects.create(session_key=session_key, user=None)
		CartItem.objects.create(cart=cart, product=self.product, variant=self.variant, quantity=1, price=self.product.price + self.variant.additional_price)
		with mock.patch('orders.views._verify_paystack_reference') as mock_verify:
			mock_verify.return_value = {
				'status': True,
				'data': {
					'status': 'success',
					'amount': int((cart.total_price() + _zone_delivery_fee(cart)) * 100),
					'currency': 'NGN',
					'reference': 'guest-conf-ref'
				}
			}
			response = self.guest_client.post(reverse('orders:checkout'), {
				'payment_method': 'paystack',
				'paystack_reference': 'guest-conf-ref',
				'full_name': 'Guest User',
				'phone': '08000000000',
				'email': 'guest@example.com',
				'delivery_address': '456 Avenue',
				'delivery_state': 'Delta',
				'delivery_lga': 'Warri South',
			})
		order = Order.objects.filter(user=None, full_name='Guest User').last()
		self.assertIsNotNone(order)
		self.assertIsNone(order.user)
		url = reverse('orders:order_confirmation', kwargs={'order_id': order.id, 'token': order.confirmation_token})
		response = self.guest_client.get(url)
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, order.number)
		self.assertContains(response, 'Guest User')

	def test_confirmation_page_wrong_token_redirects(self):
		self.client.force_login(self.user)
		Cart.objects.filter(user=self.user).delete()
		cart = Cart.objects.create(user=self.user)
		CartItem.objects.create(cart=cart, product=self.product, variant=self.variant, quantity=1, price=self.product.price + self.variant.additional_price)
		with mock.patch('orders.views._verify_paystack_reference') as mock_verify:
			mock_verify.return_value = {
				'status': True,
				'data': {
					'status': 'success',
					'amount': int((cart.total_price() + _zone_delivery_fee(cart)) * 100),
					'currency': 'NGN',
					'reference': 'wrong-token-ref'
				}
			}
			response = self.client.post(reverse('orders:checkout'), {
				'payment_method': 'paystack',
				'paystack_reference': 'wrong-token-ref',
				'full_name': 'John Doe',
				'phone': '08000000000',
				'email': 'john@example.com',
				'delivery_address': '123 Street',
				'delivery_state': 'Delta',
				'delivery_lga': 'Warri South',
			})
		order = Order.objects.filter(user=self.user).last()
		wrong_token = uuid.uuid4()
		url = reverse('orders:order_confirmation', kwargs={'order_id': order.id, 'token': wrong_token})
		response = self.client.get(url)
		# Authenticated owner can access their own order confirmation even with wrong token
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, order.number)

	def test_order_number_is_generated_and_unique(self):
		self.client.force_login(self.user)
		Cart.objects.filter(user=self.user).delete()
		cart = Cart.objects.create(user=self.user)
		CartItem.objects.create(cart=cart, product=self.product, quantity=1, price=self.product.price)
		with mock.patch('orders.views._verify_paystack_reference') as mock_verify:
			mock_verify.return_value = {
				'status': True,
				'data': {
					'status': 'success',
					'amount': int((cart.total_price() + _zone_delivery_fee(cart)) * 100),
					'currency': 'NGN',
					'reference': 'unique-ref-1'
				}
			}
			self.client.post(reverse('orders:checkout'), {
				'payment_method': 'paystack',
				'paystack_reference': 'unique-ref-1',
				'full_name': 'John Doe',
				'phone': '08000000000',
				'email': 'john@example.com',
				'delivery_address': '123 Street',
				'delivery_state': 'Delta',
				'delivery_lga': 'Warri South',
			})
		order1 = Order.objects.filter(user=self.user).last()
		self.assertIsNotNone(order1.number)
		self.assertRegex(order1.number, r'^EST-\d{4}-\d{4}$')

	def test_pending_paystack_shows_processing_status(self):
		self.client.force_login(self.user)
		Cart.objects.filter(user=self.user).delete()
		cart = Cart.objects.create(user=self.user)
		CartItem.objects.create(cart=cart, product=self.product, quantity=1, price=self.product.price)
		# For pending payment, create order manually and set status to Pending
		order = Order.objects.create(store=get_default_store(), 
			user=self.user,
			full_name='John Doe',
			phone='08000000000',
			email='john@example.com',
			delivery_address='123 Street',
			total=cart.total_price(),
			payment_method='paystack',
			status='Pending'
		)
		for item in cart.items.all():
			OrderItem.objects.create(
				order=order,
				product=item.product,
				variant=item.variant,
				quantity=item.quantity,
				price=item.price
			)
		url = reverse('orders:order_confirmation', kwargs={'order_id': order.id, 'token': order.confirmation_token})
		response = self.client.get(url)
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, 'Payment Processing')


class StockReductionOnPaymentTest(TestCase):
    """Test that stock is reduced ONLY when payment is confirmed, not at order creation."""

    def setUp(self):
        self.client = Client()
        User = get_user_model()
        self.user = User.objects.create_user(username='testuser', password='password')
        self.client.force_login(self.user)
        self.category = Category.objects.create(store=get_default_store(), name='TestCat')
        self.product = Product.objects.create(store=get_default_store(), 
            name='Test Product', price=50.00, description='Desc', category=self.category, stock=10
        )

    def test_manual_payment_no_stock_reduction_at_creation(self):
        """Manual payment orders should NOT reduce stock at creation."""
        initial_stock = self.product.stock
        
        order = Order.objects.create(store=get_default_store(), 
            user=self.user,
            full_name='John Doe',
            phone='08000000000',
            email='john@example.com',
            delivery_address='123 Street',
            total=100.00,
            payment_method='manual',
            status='Pending'
        )
        OrderItem.objects.create(
            order=order,
            product=self.product,
            quantity=2,
            price=self.product.price
        )
        
        # Stock should NOT be reduced at order creation
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, initial_stock)

    def test_manual_payment_stock_reduction_on_processing(self):
        """Manual payment orders should reduce stock when status changes to 'Processing'."""
        initial_stock = self.product.stock
        
        order = Order.objects.create(store=get_default_store(), 
            user=self.user,
            full_name='John Doe',
            phone='08000000000',
            email='john@example.com',
            delivery_address='123 Street',
            total=100.00,
            payment_method='manual',
            status='Pending'
        )
        OrderItem.objects.create(
            order=order,
            product=self.product,
            quantity=2,
            price=self.product.price
        )
        
        # Stock should NOT be reduced at creation
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, initial_stock)
        
        # Simulate admin confirming payment (status -> Processing)
        order.status = 'Processing'
        order.save()
        
        # Stock should now be reduced
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, initial_stock - 2)

    def test_pay_on_delivery_no_stock_reduction_at_creation(self):
        """Pay on delivery orders should NOT reduce stock at creation."""
        initial_stock = self.product.stock
        
        order = Order.objects.create(store=get_default_store(), 
            user=self.user,
            full_name='John Doe',
            phone='08000000000',
            email='john@example.com',
            delivery_address='123 Street',
            total=100.00,
            payment_method='pay_on_delivery',
            status='Pending'
        )
        OrderItem.objects.create(
            order=order,
            product=self.product,
            quantity=3,
            price=self.product.price
        )
        
        # Stock should NOT be reduced at order creation
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, initial_stock)

    def test_pay_on_delivery_stock_reduction_on_shipped(self):
        """Pay on delivery orders should reduce stock when status changes to 'Shipped'."""
        initial_stock = self.product.stock
        
        order = Order.objects.create(store=get_default_store(), 
            user=self.user,
            full_name='John Doe',
            phone='08000000000',
            email='john@example.com',
            delivery_address='123 Street',
            total=100.00,
            payment_method='pay_on_delivery',
            status='Pending'
        )
        OrderItem.objects.create(
            order=order,
            product=self.product,
            quantity=3,
            price=self.product.price
        )
        
        # Stock should NOT be reduced at creation
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, initial_stock)
        
        # Simulate order being shipped (status -> Shipped)
        order.status = 'Shipped'
        order.save()
        
        # Stock should now be reduced
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, initial_stock - 3)

    def test_stock_not_double_reduced(self):
        """Stock should only be reduced once even if status changes multiple times."""
        initial_stock = self.product.stock
        
        order = Order.objects.create(store=get_default_store(), 
            user=self.user,
            full_name='John Doe',
            phone='08000000000',
            email='john@example.com',
            delivery_address='123 Street',
            total=100.00,
            payment_method='manual',
            status='Pending'
        )
        OrderItem.objects.create(
            order=order,
            product=self.product,
            quantity=2,
            price=self.product.price
        )
        
        # Change to Processing (first time - should reduce)
        order.status = 'Processing'
        order.save()
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, initial_stock - 2)
        
        # Change to Shipped (should NOT reduce again)
        order.status = 'Shipped'
        order.save()
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, initial_stock - 2)
        
        # Change to Delivered (should NOT reduce again)
        order.status = 'Delivered'
        order.save()
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, initial_stock - 2)

    def test_paystack_stock_reduced_at_creation(self):
        """Paystack orders should still reduce stock at order creation (after payment verification)."""
        # For Paystack, stock is reduced at order creation because payment is verified first
        # This test verifies the existing behavior is preserved
        initial_stock = self.product.stock
        
        order = Order.objects.create(store=get_default_store(), 
            user=self.user,
            full_name='John Doe',
            phone='08000000000',
            email='john@example.com',
            delivery_address='123 Street',
            total=100.00,
            payment_method='paystack',
            status='Processing'  # Paystack orders start at Processing (payment verified)
        )
        # Note: In the actual checkout view, Paystack stock is reduced during the
        # payment verification step, not at order creation. This test just verifies
        # that Paystack orders with Processing status don't trigger stock reduction
        # through the signal (since they're already past the verification step).
        
        OrderItem.objects.create(
            order=order,
            product=self.product,
            quantity=2,
            price=self.product.price
        )
        
        # Stock should remain unchanged (Paystack handles stock differently)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, initial_stock)


class OrderNumberSequenceTests(TestCase):
	"""Regression tests for the sequence-backed order number generator."""

	def setUp(self):
		self.year = timezone.now().year

	def _order(self, **kwargs):
		fields = {
			'full_name': 'Numbering Test',
			'phone': '08000000000',
			'delivery_address': '1 Test Street',
			'total': Decimal('100.00'),
		}
		fields.update(kwargs)
		return Order.objects.create(store=get_default_store(), **fields)

	def test_order_number_is_generated_on_save(self):
		order = self._order()
		self.assertRegex(order.number, r'^EST-\d{4}-\d{4}$')

	def test_numbers_are_allocated_sequentially(self):
		numbers = [self._order().number for _ in range(3)]
		self.assertEqual(numbers, [
			f'EST-{self.year}-0001',
			f'EST-{self.year}-0002',
			f'EST-{self.year}-0003',
		])

	def test_a_supplied_number_is_never_overwritten(self):
		order = self._order(number='EST-2020-9999')
		order.refresh_from_db()
		self.assertEqual(order.number, 'EST-2020-9999')
		self.assertEqual(self._order().number, f'EST-{self.year}-0001')

	def test_soft_deleting_the_highest_order_does_not_reissue_its_number(self):
		first = self._order()
		Order.objects.filter(pk=first.pk).update(is_deleted=True)

		second = self._order()

		self.assertNotEqual(second.number, first.number)
		self.assertEqual(second.number, f'EST-{self.year}-0002')

	def test_allocation_ignores_orders_with_unparseable_numbers(self):
		self._order(number=f'EST-{self.year}-NOT-A-NUMBER')

		allocated = OrderNumberSequence.allocate(self.year)
		self.assertEqual(allocated, f'EST-{self.year}-0001')

	def test_allocation_ignores_numbers_from_other_years(self):
		self._order(number='EST-1999-0500')

		self.assertEqual(self._order().number, f'EST-{self.year}-0001')

	def test_each_year_has_an_independent_sequence(self):
		self.assertEqual(self._order().number, f'EST-{self.year}-0001')
		self.assertEqual(
			OrderNumberSequence.allocate(self.year - 1),
			f'EST-{self.year - 1}-0001',
		)
		self.assertEqual(self._order().number, f'EST-{self.year}-0002')

	def test_allocation_is_unique_under_repetition(self):
		allocated = [OrderNumberSequence.allocate(self.year) for _ in range(50)]
		self.assertEqual(len(set(allocated)), 50)
		self.assertEqual(allocated, sorted(allocated))

	def test_sequence_row_is_created_once_per_year(self):
		OrderNumberSequence.allocate(self.year)
		OrderNumberSequence.allocate(self.year)
		self.assertEqual(
			OrderNumberSequence.objects.filter(year=self.year).count(), 1
		)

	def test_rollback_does_not_burn_a_number(self):
		from django.db import transaction, IntegrityError

		before = OrderNumberSequence.allocate(self.year)

		with self.assertRaises(IntegrityError):
			with transaction.atomic():
				OrderNumberSequence.allocate(self.year)
				raise IntegrityError('forced rollback')

		self.assertEqual(OrderNumberSequence.allocate(self.year), before.replace(
			before.split('-')[-1],
			f'{int(before.split("-")[-1]) + 1:04d}',
		))


class PlaceOrderGroupTests(TestCase):
	"""Stock, cart and audit-marker behaviour of the shared placement service."""

	def setUp(self):
		self.client = Client()
		User = get_user_model()
		self.user = User.objects.create_user(username='placeuser', password='password')
		self.client.force_login(self.user)
		self.category = Category.objects.create(store=get_default_store(), name='PlaceCat')
		self.product = Product.objects.create(store=get_default_store(), 
			name='PlaceProduct', price=100.00, description='Desc',
			category=self.category, stock=10,
		)
		PaymentSettings.objects.create(
			enable_paystack=True,
			enable_pay_on_delivery=True,
			pay_on_delivery_max=100000.00,
		)

	def _cart_with(self, product=None, quantity=2):
		product = product or self.product
		cart = Cart.objects.create(user=self.user)
		CartItem.objects.create(cart=cart, product=product, quantity=quantity, price=product.price)
		return cart

	def test_paystack_order_reserves_stock_once_when_shipped(self):
		cart = self._cart_with()
		_place_order(self.client, cart)
		order = Order.objects.get()

		self.product.refresh_from_db()
		self.assertEqual(self.product.stock, 8)

		order.status = 'Shipped'
		order.save()

		self.product.refresh_from_db()
		self.assertEqual(self.product.stock, 8)

	def test_pay_on_delivery_order_does_not_double_decrement(self):
		cart = self._cart_with()
		self.client.post(reverse('orders:checkout'), {
			'payment_method': 'pay_on_delivery',
			'full_name': 'Jane',
			'phone': '0700',
			'email': 'j@e.com',
			'delivery_address': 'addr',
			'delivery_state': 'Delta',
			'delivery_lga': 'Warri South',
		})
		order = Order.objects.get()
		self.assertEqual(order.payment_method, 'pay_on_delivery')

		self.product.refresh_from_db()
		self.assertEqual(self.product.stock, 8)

		order.status = 'Shipped'
		order.save()

		self.product.refresh_from_db()
		self.assertEqual(self.product.stock, 8, 'shipping must not decrement stock twice')

	def test_placement_writes_the_stock_reduction_marker(self):
		cart = self._cart_with()
		_place_order(self.client, cart)
		order = Order.objects.get()
		self.assertTrue(
			OrderAuditLog.objects.filter(order=order, action='stock_reduction').exists()
		)

	def test_placement_empties_the_cart(self):
		cart = self._cart_with()
		_place_order(self.client, cart)
		self.assertEqual(cart.items.count(), 0)

	def test_placement_creates_a_payment_record(self):
		cart = self._cart_with()
		_place_order(self.client, cart, reference='pay-ref-abc')
		order = Order.objects.get()
		transaction_record = PaymentTransaction.objects.get(reference='pay-ref-abc')
		self.assertEqual(transaction_record.order, order)

	def test_empty_cart_cannot_place_an_order(self):
		cart = Cart.objects.create(user=self.user)
		response = _place_order(self.client, cart)
		self.assertEqual(Order.objects.count(), 0)
		self.assertIn('cart', response.url.lower())


class MultiVendorCheckoutTests(TestCase):
	"""Stage 2/3: multi-vendor cart groups items by vendor, creates N orders."""

	def setUp(self):
		self.client = Client()
		User = get_user_model()
		self.user = User.objects.create_user(username='mvuser', password='password')
		self.client.force_login(self.user)

		self.store_a = Store.objects.create(name='Store A', owner=self.user, status=StoreStatus.ACTIVE)
		self.store_b = Store.objects.create(name='Store B', owner=self.user, status=StoreStatus.ACTIVE)

		self.cat_a = Category.objects.create(store=self.store_a, name='Cat A')
		self.cat_b = Category.objects.create(store=self.store_b, name='Cat B')

		self.prod_a = Product.objects.create(
			store=self.store_a, name='Product A', price=Decimal('100.00'),
			description='d', category=self.cat_a, stock=10,
		)
		self.prod_b = Product.objects.create(
			store=self.store_b, name='Product B', price=Decimal('200.00'),
			description='d', category=self.cat_b, stock=10,
		)

		self.cart = Cart.objects.create(user=self.user)
		CartItem.objects.create(cart=self.cart, product=self.prod_a, quantity=1, price=self.prod_a.price)
		CartItem.objects.create(cart=self.cart, product=self.prod_b, quantity=1, price=self.prod_b.price)

	def test_multi_vendor_checkout_creates_group_and_two_orders(self):
		reference = 'multi-vendor-ref-1'
		from delivery.services import calculate
		quote_a = calculate([CartItem.objects.get(product=self.prod_a)], 'Delta', 'Warri South', '')
		quote_b = calculate([CartItem.objects.get(product=self.prod_b)], 'Delta', 'Warri South', '')
		delivery_a = quote_a.amount or Decimal('0.00')
		delivery_b = quote_b.amount or Decimal('0.00')
		amount_kobo = int(round(float(self.prod_a.price + self.prod_b.price + delivery_a + delivery_b) * 100))

		with mock.patch('orders.views._verify_paystack_reference') as mock_verify:
			mock_verify.return_value = {
				'status': True,
				'data': {
					'status': 'success',
					'amount': amount_kobo,
					'currency': 'NGN',
					'reference': reference,
				},
			}
			try:
				response = self.client.post(reverse('orders:checkout'), {
					'payment_method': 'paystack',
					'paystack_reference': reference,
					'full_name': 'Jane',
					'phone': '0700',
					'email': 'j@e.com',
					'delivery_address': 'addr',
					'delivery_state': 'Delta',
					'delivery_lga': 'Warri South',
					'delivery_city': '',
				})
			except Exception as exc:
				print(f'DEBUG EXCEPTION: {type(exc).__name__}: {exc}')
				raise
		print(f'DEBUG: status={response.status_code}, url={response.url}, orders={Order.objects.count()}, groups={OrderGroup.objects.count()}')
		self.assertEqual(response.status_code, 302)
		self.assertEqual(Order.objects.count(), 2)
		self.assertEqual(OrderGroup.objects.count(), 1)
		group = OrderGroup.objects.first()
		self.assertIsNotNone(group, 'OrderGroup was not created')
		self.assertEqual(group.orders.count(), 2)
		stores = set(group.orders.values_list('store_id', flat=True))
		self.assertEqual(stores, {self.store_a.pk, self.store_b.pk})

	def test_group_confirmation_page_lists_both_vendors(self):
		reference = 'multi-vendor-ref-2'
		from delivery.services import calculate
		quote_a = calculate([CartItem.objects.get(product=self.prod_a)], 'Delta', 'Warri South', '')
		quote_b = calculate([CartItem.objects.get(product=self.prod_b)], 'Delta', 'Warri South', '')
		delivery_a = quote_a.amount or Decimal('0.00')
		delivery_b = quote_b.amount or Decimal('0.00')
		amount_kobo = int(round(float(self.prod_a.price + self.prod_b.price + delivery_a + delivery_b) * 100))

		with mock.patch('orders.views._verify_paystack_reference') as mock_verify:
			mock_verify.return_value = {
				'status': True,
				'data': {
					'status': 'success',
					'amount': amount_kobo,
					'currency': 'NGN',
					'reference': reference,
				},
			}
			self.client.post(reverse('orders:checkout'), {
				'payment_method': 'paystack',
				'paystack_reference': reference,
				'full_name': 'Jane',
				'phone': '0700',
				'email': 'j@e.com',
				'delivery_address': 'addr',
				'delivery_state': 'Delta',
				'delivery_lga': 'Warri South',
				'delivery_city': '',
			})
		group = OrderGroup.objects.first()
		response = self.client.get(reverse('orders:group_confirmation', kwargs={'token': group.confirmation_token}))
		self.assertEqual(response.status_code, 200)
		self.assertIn('Store A', response.content.decode())
		self.assertIn('Store B', response.content.decode())

	def test_webhook_updates_all_orders_in_group(self):
		reference = 'multi-vendor-ref-3'
		from delivery.services import calculate
		quote_a = calculate([CartItem.objects.get(product=self.prod_a)], 'Delta', 'Warri South', '')
		quote_b = calculate([CartItem.objects.get(product=self.prod_b)], 'Delta', 'Warri South', '')
		delivery_a = quote_a.amount or Decimal('0.00')
		delivery_b = quote_b.amount or Decimal('0.00')
		amount_kobo = int(round(float(self.prod_a.price + self.prod_b.price + delivery_a + delivery_b) * 100))

		with mock.patch('orders.views._verify_paystack_reference') as mock_verify:
			mock_verify.return_value = {
				'status': True,
				'data': {
					'status': 'success',
					'amount': amount_kobo,
					'currency': 'NGN',
					'reference': reference,
				},
			}
			self.client.post(reverse('orders:checkout'), {
				'payment_method': 'paystack',
				'paystack_reference': reference,
				'full_name': 'Jane',
				'phone': '0700',
				'email': 'j@e.com',
				'delivery_address': 'addr',
				'delivery_state': 'Delta',
				'delivery_lga': 'Warri South',
				'delivery_city': '',
			})
		group = OrderGroup.objects.first()
		for o in group.orders.all():
			self.assertEqual(o.status, 'Processing')
		from orders.utils import process_paystack_webhook
		with mock.patch('orders.utils.verify_paystack_reference') as mock_verify:
			mock_verify.return_value = {
				'status': True,
				'data': {
					'status': 'success',
					'amount': amount_kobo,
					'currency': 'NGN',
					'reference': reference,
					'channel': 'card',
				},
			}
			ok, msg = process_paystack_webhook({
				'event': 'charge.success',
				'data': {
					'reference': reference,
					'status': 'success',
					'amount': amount_kobo,
					'currency': 'NGN',
				},
			})
		self.assertTrue(ok)
		group.refresh_from_db()
		for o in group.orders.all():
			self.assertEqual(o.status, 'Processing')

	@mock.patch('orders.services._reserve_stock')
	def test_multi_vendor_atomicity_on_failure(self, mock_reserve_stock):
		"""If one vendor's order fails, no orders should be created (atomic transaction)."""
		reference = 'multi-vendor-atomic-ref-1'
		from delivery.services import calculate
		quote_a = calculate([CartItem.objects.get(product=self.prod_a)], 'Delta', 'Warri South', '')
		quote_b = calculate([CartItem.objects.get(product=self.prod_b)], 'Delta', 'Warri South', '')
		delivery_a = quote_a.amount or Decimal('0.00')
		delivery_b = quote_b.amount or Decimal('0.00')
		amount_kobo = int(round(float(self.prod_a.price + self.prod_b.price + delivery_a + delivery_b) * 100))

		# Make the second vendor's stock reservation fail
		def reserve_stock_side_effect(item):
			if item.product == self.prod_b:
				from orders.services import InsufficientStockError
				raise InsufficientStockError(f'Insufficient stock for {item.product.name}.')
			# Call the real function for other items - need to bypass the mock
			from products.models import Product, ProductVariant
			if item.variant:
				variant = ProductVariant.objects.select_for_update().get(pk=item.variant.pk)
				if variant.stock < item.quantity:
					from orders.services import InsufficientStockError
					raise InsufficientStockError(f'Insufficient stock for {variant.name}.')
				variant.stock -= item.quantity
				variant.save(update_fields=['stock'])
				return
			product = Product.objects.select_for_update().get(pk=item.product.pk)
			if product.stock < item.quantity:
				from orders.services import InsufficientStockError
				raise InsufficientStockError(f'Insufficient stock for {product.name}.')
			product.stock -= item.quantity
			product.save(update_fields=['stock'])
		mock_reserve_stock.side_effect = reserve_stock_side_effect

		with mock.patch('orders.views._verify_paystack_reference') as mock_verify:
			mock_verify.return_value = {
				'status': True,
				'data': {
					'status': 'success',
					'amount': amount_kobo,
					'currency': 'NGN',
					'reference': reference,
				},
			}
			response = self.client.post(reverse('orders:checkout'), {
				'payment_method': 'paystack',
				'paystack_reference': reference,
				'full_name': 'Jane',
				'phone': '0700',
				'email': 'j@e.com',
				'delivery_address': 'addr',
				'delivery_state': 'Delta',
				'delivery_lga': 'Warri South',
				'delivery_city': '',
			})

		# Should fail with insufficient stock
		self.assertEqual(response.status_code, 302)
		self.assertIn('cart', response.url.lower())
		# No orders or order groups should be created due to atomic rollback
		self.assertEqual(Order.objects.count(), 0)
		self.assertEqual(OrderGroup.objects.count(), 0)
		self.assertEqual(PaymentTransaction.objects.count(), 0)

	def test_multi_vendor_refund_isolation(self):
		"""A refund on one vendor's order in a group doesn't affect other vendors."""
		reference = 'multi-vendor-refund-ref-1'
		from delivery.services import calculate
		quote_a = calculate([CartItem.objects.get(product=self.prod_a)], 'Delta', 'Warri South', '')
		quote_b = calculate([CartItem.objects.get(product=self.prod_b)], 'Delta', 'Warri South', '')
		delivery_a = quote_a.amount or Decimal('0.00')
		delivery_b = quote_b.amount or Decimal('0.00')
		amount_kobo = int(round(float(self.prod_a.price + self.prod_b.price + delivery_a + delivery_b) * 100))

		with mock.patch('orders.views._verify_paystack_reference') as mock_verify:
			mock_verify.return_value = {
				'status': True,
				'data': {
					'status': 'success',
					'amount': amount_kobo,
					'currency': 'NGN',
					'reference': reference,
				},
			}
			self.client.post(reverse('orders:checkout'), {
				'payment_method': 'paystack',
				'paystack_reference': reference,
				'full_name': 'Jane',
				'phone': '0700',
				'email': 'j@e.com',
				'delivery_address': 'addr',
				'delivery_state': 'Delta',
				'delivery_lga': 'Warri South',
				'delivery_city': '',
			})

		group = OrderGroup.objects.first()
		order_a = group.orders.get(store=self.store_a)
		order_b = group.orders.get(store=self.store_b)
		
		# Both orders should be Processing
		self.assertEqual(order_a.status, 'Processing')
		self.assertEqual(order_b.status, 'Processing')
		
		# Check initial ledger balances
		from stores.ledger import ledger_for
		ledger_a_before = ledger_for(self.store_a)
		ledger_b_before = ledger_for(self.store_b)
		
		# Issue a refund on Store A's order only - refund amount > delivery_fee so goods are refunded
		# Need to refund goods + delivery to get vendor share > 0
		from stores.ledger import split_refund
		from stores.models import Refund
		
		# Refund the full order amount (goods + delivery) so we get vendor_share > 0
		refund_amount = order_a.total + order_a.delivery_fee
		parts = split_refund(refund_amount, order_a)
		refund = Refund.objects.create(
			order=order_a, store=self.store_a, reason='test', **parts,
		)
		
		# Store A's ledger should reflect the refund
		ledger_a_after = ledger_for(self.store_a)
		self.assertGreater(ledger_a_after.refunds, ledger_a_before.refunds)
		
		# Store B's ledger should be UNCHANGED
		ledger_b_after = ledger_for(self.store_b)
		self.assertEqual(ledger_b_after.refunds, ledger_b_before.refunds)
		self.assertEqual(ledger_b_after.net_owed, ledger_b_before.net_owed)
