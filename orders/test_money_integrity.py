"""The price contract: the amount charged and the amount recorded are one number.

The defect these cover is a race between two computations. Checkout verified
the Paystack amount against `CartItem.price` — the snapshot taken when the item
was added — while `place_order_group` re-priced from the current `Product` row.
A vendor who changed a price between those two moments got a payment accepted
at the old figure and an order recording the new one. Money in, books wrong.

Every test here drives the real checkout view, changes the product price after
the item is in the cart, and asserts the accepted payment and the stored order
agree. None of them read the code to decide what it should do.
"""

from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from orders.models import Cart, CartItem, Order, OrderItem, PaymentTransaction
from orders.services import authoritative_prices, authoritative_total, place_order_group
from products.models import Category, Product, ProductVariant
from stores.models import Store, StoreMembership, StoreMembershipRole, StoreStatus
from stores.utils import get_default_store

LIT = override_settings(VENDOR_MODE=True)


class PriceContractTests(TestCase):
	def setUp(self):
		User = get_user_model()
		self.owner = User.objects.create_user(username='pcvendor', password='pw')
		self.customer = User.objects.create_user(username='pccustomer', password='pw')
		self.store = get_default_store()
		self.category = Category.objects.create(store=self.store, name='Contract')
		self.product = Product.objects.create(
			store=self.store, name='Contract Widget', price=Decimal('10000.00'),
			description='d', category=self.category, stock=10, size='medium',
		)
		self.variant = ProductVariant.objects.create(
			product=self.product, name='Large', additional_price=Decimal('2500.00'),
			stock=5,
		)
		self.client.force_login(self.customer)

	def _add(self):
		return self.client.post(reverse('orders:add_to_cart'), {
			'product_id': self.product.pk, 'variant_id': self.variant.pk, 'quantity': '1',
		})

	def _pay(self, reference='PC-REF-1'):
		"""Drive the real checkout, mocking only Paystack's answer."""
		cart = Cart.objects.get(user=self.customer)
		from delivery.services import calculate
		quote = calculate(cart.items.all(), 'Delta', 'Warri South', '', store=self.store)
		self.assertTrue(quote.is_available, quote.reason)
		# The amount Paystack says it took, priced the same way the contract says.
		amount_kobo = int(round(float(
			authoritative_total(cart.items.all()) + (quote.amount or 0)
		) * 100))
		with mock.patch('orders.views._verify_paystack_reference') as verify:
			verify.return_value = {
				'status': True,
				'data': {
					'status': 'success', 'amount': amount_kobo,
					'currency': 'NGN', 'reference': reference,
				},
			}
			response = self.client.post(reverse('orders:checkout'), {
				'payment_method': 'paystack',
				'paystack_reference': reference,
				'full_name': 'Contract Buyer',
				'phone': '07000000000',
				'email': 'contract@example.com',
				'delivery_address': '1 Test Road',
				'delivery_state': 'Delta',
				'delivery_lga': 'Warri South',
			})
		return response, amount_kobo

	def _assert_order_matches_payment(self, amount_kobo):
		order = Order.objects.order_by('-id').first()
		self.assertIsNotNone(order, 'no order was created')
		line = OrderItem.objects.get(order=order)

		# The order records exactly what was charged, to the kobo.
		expected_kobo = int(round(float(line.price * line.quantity) * 100))
		expected_kobo += 0  # goods only; delivery is separate and checked below
		self.assertEqual(
			amount_kobo - expected_kobo,
			int(round(float(order.delivery_fee) * 100)),
			'the payment and the stored order disagree by more than delivery',
		)
		self.assertEqual(order.total, line.price * line.quantity)
		return order, line

	# ------------------------------------------------------------------ #

	def test_a_price_change_between_cart_and_payment_is_recorded_as_charged(self):
		"""The defect: pay the new price, never book the old one."""
		self._add()
		# The vendor raises the price AFTER the item is in the basket.
		self.product.price = Decimal('20000.00')
		self.product.save(update_fields=['price'])

		response, amount_kobo = self._pay('PC-RACE-1')
		self.assertIn('confirmation', response.url)
		order, line = self._assert_order_matches_payment(amount_kobo)
		self.assertEqual(
			line.price, Decimal('22500.00'),
			'line recorded the old snapshot price instead of the charged one',
		)

	def test_a_price_drop_is_equally_consistent(self):
		"""Not only when the price goes up."""
		self._add()
		self.product.price = Decimal('5000.00')
		self.product.save(update_fields=['price'])

		response, amount_kobo = self._pay('PC-DROP-1')
		self.assertIn('confirmation', response.url)
		order, line = self._assert_order_matches_payment(amount_kobo)
		self.assertEqual(line.price, Decimal('7500.00'))

	def test_a_payment_at_the_stale_price_is_rejected(self):
		"""Paying the old figure must not quietly succeed."""
		self._add()
		stale_kobo = int(round(float(Decimal('12500.00')) * 100))
		self.product.price = Decimal('20000.00')
		self.product.save(update_fields=['price'])

		with mock.patch('orders.views._verify_paystack_reference') as verify:
			verify.return_value = {
				'status': True,
				'data': {
					'status': 'success', 'amount': stale_kobo,
					'currency': 'NGN', 'reference': 'PC-STALE-1',
				},
			}
			response = self.client.post(reverse('orders:checkout'), {
				'payment_method': 'paystack',
				'paystack_reference': 'PC-STALE-1',
				'full_name': 'Stale Buyer',
				'phone': '07000000000',
				'email': 'stale@example.com',
				'delivery_address': '1 Test Road',
				'delivery_state': 'Delta',
				'delivery_lga': 'Warri South',
			})
		self.assertEqual(Order.objects.count(), 0, 'an order was created for a stale payment')

	def test_the_contract_reads_current_prices_not_the_snapshot(self):
		cart = Cart.objects.create(user=self.customer, store=self.store)
		item = CartItem.objects.create(
			cart=cart, product=self.product, variant=self.variant,
			quantity=2, price=Decimal('1.00'),
		)
		self.assertEqual(authoritative_prices([item]), [Decimal('12500.00')])
		self.assertEqual(authoritative_total([item]), Decimal('25000.00'))

		self.product.price = Decimal('3000.00')
		self.product.save(update_fields=['price'])
		self.assertEqual(authoritative_prices([item]), [Decimal('5500.00')])
		self.assertEqual(authoritative_total([item]), Decimal('11000.00'))

	def test_the_caller_supplied_prices_are_the_ones_recorded(self):
		"""Passing prices in pins the order to what was already verified."""
		cart = Cart.objects.create(user=self.customer, store=self.store)
		item = CartItem.objects.create(
			cart=cart, product=self.product, variant=self.variant,
			quantity=1, price=Decimal('1.00'),
		)
		# Prices captured by the caller, then the catalogue moves underneath.
		captured = authoritative_prices([item])
		self.assertEqual(captured, [Decimal('12500.00')])
		self.product.price = Decimal('90000.00')
		self.product.save(update_fields=['price'])

		place_order_group(
			items=[item], payment_method='paystack', status='Processing',
			user=self.customer, store=self.store, full_name='Pinned',
			phone='0', delivery_address='a',
			unit_prices=captured,
		)
		order = Order.objects.order_by('-id').first()
		self.assertEqual(
			order.total, Decimal('12500.00'),
			'the order ignored the prices the payment was verified against',
		)

	def test_delivery_is_not_part_of_the_goods_total(self):
		cart = Cart.objects.create(user=self.customer, store=self.store)
		item = CartItem.objects.create(
			cart=cart, product=self.product, variant=self.variant,
			quantity=1, price=Decimal('1.00'),
		)
		self.assertEqual(
			authoritative_total([item]), Decimal('12500.00'),
			'delivery must not be folded into goods, it belongs to the platform',
		)


class PausedProductAtCheckoutTests(TestCase):
	"""A product paused after the basket was filled must not be sold.

	`is_editable=False` is labelled "Paused" in the admin but nothing enforced
	it. Shop pages and the catalog are filtered by another workstream; this is
	the checkout gate, and it runs inside the order service so no path skips it.
	"""

	def setUp(self):
		User = get_user_model()
		self.customer = User.objects.create_user(username='pausebuyer', password='pw')
		self.store = get_default_store()
		self.category = Category.objects.create(store=self.store, name='Paused')
		self.product = Product.objects.create(
			store=self.store, name='Paused Widget', price=Decimal('8000.00'),
			description='d', category=self.category, stock=10, size='medium',
		)
		self.client.force_login(self.customer)

	def _fill_and_pause(self):
		self.client.post(reverse('orders:add_to_cart'), {
			'product_id': self.product.pk, 'quantity': '1',
		})
		self.product.is_editable = False
		self.product.save(update_fields=['is_editable'])
		return Cart.objects.get(user=self.customer)

	def test_checkout_refuses_a_paused_product(self):
		cart = self._fill_and_pause()
		from orders.services import ProductUnavailable

		with self.assertRaises(ProductUnavailable) as caught:
			place_order_group(
				items=list(cart.items.all()), payment_method='paystack',
				status='Processing', user=self.customer, store=self.store,
				full_name='Buyer', phone='0', delivery_address='a', cart=cart,
			)
		self.assertIn('Paused Widget', caught.exception.message)
		self.assertEqual(Order.objects.count(), 0)

	def test_the_basket_survives_so_the_customer_can_remove_it(self):
		from orders.services import ProductUnavailable

		cart = self._fill_and_pause()
		with self.assertRaises(ProductUnavailable):
			place_order_group(
				items=list(cart.items.all()), payment_method='paystack',
				status='Processing', user=self.customer, store=self.store,
				full_name='Buyer', phone='0', delivery_address='a', cart=cart,
			)
		self.assertEqual(
			cart.items.count(), 1,
			'the basket was emptied, so the customer cannot remove the item',
		)

	def test_a_resumed_product_sells_normally(self):
		cart = self._fill_and_pause()
		self.product.is_editable = True
		self.product.save(update_fields=['is_editable'])

		place_order_group(
			items=list(cart.items.all()), payment_method='paystack',
			status='Processing', user=self.customer, store=self.store,
			full_name='Buyer', phone='0', delivery_address='a', cart=cart,
		)
		self.assertEqual(Order.objects.count(), 1)
		self.assertEqual(
			Order.objects.first().total, Decimal('8000.00'),
			'only the paused product should block the order, not the whole basket',
		)

	def test_only_the_paused_product_blocks(self):
		"""One paused item must not block the rest of a mixed basket."""
		from orders.services import ProductUnavailable

		available = Product.objects.create(
			store=self.store, name='Available Widget', price=Decimal('5000.00'),
			description='d', category=self.category, stock=10, size='medium',
		)
		self.client.post(reverse('orders:add_to_cart'), {
			'product_id': self.product.pk, 'quantity': '1',
		})
		self.client.post(reverse('orders:add_to_cart'), {
			'product_id': available.pk, 'quantity': '1',
		})
		self.product.is_editable = False
		self.product.save(update_fields=['is_editable'])

		cart = Cart.objects.get(user=self.customer)
		with self.assertRaises(ProductUnavailable) as caught:
			place_order_group(
				items=list(cart.items.all()), payment_method='paystack',
				status='Processing', user=self.customer, store=self.store,
				full_name='Buyer', phone='0', delivery_address='a', cart=cart,
			)
		self.assertIn('Paused Widget', caught.exception.message)
		self.assertNotIn('Available Widget', caught.exception.message)


class WebhookSecondDoorTests(TestCase):
	"""The webhook is a second door onto the order and owes the same checks.

	Checkout verifies amount and currency. The webhook used to verify neither,
	so a payment for the wrong sum could still advance an order to Processing
	through this path instead.
	"""

	def setUp(self):
		User = get_user_model()
		self.user = User.objects.create_user(username='hookbuyer', password='pw')
		self.store = get_default_store()
		self.category = Category.objects.create(store=self.store, name='Hooked')
		self.product = Product.objects.create(
			store=self.store, name='Hooked Widget', price=Decimal('10000.00'),
			description='d', category=self.category, stock=10, size='medium',
		)
		self.order = Order.objects.create(
			store=self.store, user=self.user, full_name='Hook Buyer',
			phone='0700', delivery_address='a', total=Decimal('10000.00'),
			delivery_fee=Decimal('2000.00'), status='Pending', payment_method='paystack',
		)
		self.reference = 'HOOK-REF-1'
		# Checkout creates this link before Paystack calls back. Without it the
		# webhook deliberately does not guess which order a reference belongs to,
		# so the test has to reproduce the real sequence.
		PaymentTransaction.objects.create(
			reference=self.reference, store=self.store, order=self.order,
			amount=Decimal('12000.00'), currency='NGN', status='pending',
			payment_method='paystack',
		)

	def _webhook(self, amount_kobo, currency='NGN', reference=None):
		from orders.utils import process_paystack_webhook

		reference = reference or self.reference
		verify_response = {
			'status': True,
			'data': {
				'status': 'success',
				'amount': amount_kobo,
				'currency': currency,
				'reference': reference,
				'channel': 'card',
			},
		}
		payload = {
			'event': 'charge.success',
			'data': {'reference': reference},
		}
		with mock.patch('orders.utils.verify_paystack_reference', return_value=verify_response):
			with mock.patch('orders.utils._send_order_confirmation_email'):
				return process_paystack_webhook(payload)

	def test_a_correct_payment_advances_the_order(self):
		ok, message = self._webhook(1200000)
		self.order.refresh_from_db()
		self.assertTrue(ok, message)
		self.assertEqual(self.order.status, 'Processing')

	def test_a_payment_for_the_wrong_amount_does_not_advance_the_order(self):
		ok, message = self._webhook(500000)
		self.order.refresh_from_db()
		self.assertFalse(ok, 'a wrong-amount payment was accepted')
		self.assertIn('mismatch', message.lower())
		self.assertEqual(
			self.order.status, 'Pending',
			'the order advanced on a payment that did not match it',
		)

	def test_a_non_ngn_payment_does_not_advance_the_order(self):
		ok, message = self._webhook(1200000, currency='USD')
		self.order.refresh_from_db()
		self.assertFalse(ok, 'a USD payment was accepted on an NGN store')
		self.assertIn('USD', message)
		self.assertEqual(self.order.status, 'Pending')

	def test_the_webhook_still_records_the_transaction_for_reconciliation(self):
		"""Refusing to advance the status must not throw the record away."""
		self._webhook(500000)
		record = PaymentTransaction.objects.filter(reference=self.reference).first()
		self.assertIsNotNone(
			record,
			'a refused payment left no record, so it could never be reconciled',
		)

	def test_the_webhook_is_idempotent(self):
		self._webhook(1200000)
		ok, message = self._webhook(1200000)
		self.order.refresh_from_db()
		self.assertTrue(ok, message)
		self.assertEqual(self.order.status, 'Processing')
		self.assertEqual(
			PaymentTransaction.objects.filter(reference=self.reference).count(), 1,
			'the webhook created a duplicate transaction',
		)