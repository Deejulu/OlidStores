"""A customer cancelling their own order.

The returns policy, the help page and the chat replies all promise a Cancel Order
button, so this endpoint is what makes that copy true. Two things it must not
become:

  * a way to cancel somebody else's order, or to find out that an order id
    exists at all
  * a way to hand back stock that was never taken, or to take the same stock
    back twice

The stock rules are not reimplemented here. Setting the status runs the existing
post_save signal, which calls orders.utils.reverse_order_stock, and that helper
is the only thing in the codebase allowed to give a unit back.
"""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from orders.models import Order, OrderAuditLog, PaymentTransaction
from products.models import Category, Product
from stores.models import Store, StoreStatus
from stores.utils import get_default_store


class CustomerCancellationTests(TestCase):

	def setUp(self):
		User = get_user_model()
		self.customer = User.objects.create_user(
			username='canceller', password='pw', email='me@example.test',
		)
		self.stranger = User.objects.create_user(
			username='stranger', password='pw', email='them@example.test',
		)
		self.store = get_default_store()
		self.category = Category.objects.create(store=self.store, name='Gadgets')
		self.product = Product.objects.create(
			store=self.store, name='Cancellable Widget', price=Decimal('10.00'),
			description='d', category=self.category, stock=10,
		)
		self.client.force_login(self.customer)

	def order(self, *, user=None, status='Pending', quantity=3, stock=10):
		"""An order placed the way the platform places them: stock reserved.

		The reservation is what the reversal helper keys off. An order made by
		hand has no marker, and reversing it would inflate inventory, so the
		marker is written here rather than pretending the helper would cope.
		"""
		Product.objects.filter(pk=self.product.pk).update(stock=stock - quantity)
		order = Order.objects.create(
			store=self.store, user=user or self.customer, full_name='Buyer',
			phone='0700000000', email='me@example.test',
			delivery_address='1 Main Street', total=Decimal('30.00'),
			payment_method='paystack', status=status,
		)
		order.items.create(
			product=self.product, quantity=quantity, price=self.product.price,
		)
		OrderAuditLog.objects.create(
			order=order, action='stock_reduction',
			changes={'reduced': True, 'payment_method': 'paystack'},
		)
		return order

	# -- the happy path ----------------------------------------------------

	def test_a_customer_can_cancel_their_pending_order(self):
		order = self.order()
		response = self.client.post(
			reverse('users:order_cancel', args=[order.pk])
		)
		self.assertRedirects(response, reverse('users:order_history'))
		order.refresh_from_db()
		self.assertEqual(order.status, 'Cancelled')

	def test_cancelling_returns_the_reserved_stock(self):
		order = self.order(quantity=3, stock=10)
		self.assertEqual(
			Product.objects.get(pk=self.product.pk).stock, 7,
			'the fixture is wrong: the reservation should have taken 3',
		)
		self.client.post(reverse('users:order_cancel', args=[order.pk]))
		self.assertEqual(Product.objects.get(pk=self.product.pk).stock, 10)
		self.assertTrue(
			OrderAuditLog.objects.filter(
				order=order, action='stock_reversal',
			).exists(),
			'the reversal must go through the helper, which is what writes the '
			'audit marker the double-reversal guard reads',
		)

	def test_a_processing_order_can_still_be_cancelled(self):
		order = self.order(status='Processing')
		self.client.post(reverse('users:order_cancel', args=[order.pk]))
		order.refresh_from_db()
		self.assertEqual(order.status, 'Cancelled')

	# -- what must not happen ---------------------------------------------

	def test_a_shipped_order_cannot_be_cancelled(self):
		order = self.order(status='Shipped')
		response = self.client.post(
			reverse('users:order_cancel', args=[order.pk]), follow=True,
		)
		self.assertContains(response, 'support')
		order.refresh_from_db()
		self.assertEqual(order.status, 'Shipped')
		self.assertEqual(Product.objects.get(pk=self.product.pk).stock, 7)

	def test_a_paid_order_cannot_be_cancelled_by_the_customer(self):
		"""Cancelling a paid order means refunding it. That is not a button."""
		order = self.order()
		PaymentTransaction.objects.create(
			order=order, store=self.store, reference='PS-REF', status='success',
			amount=Decimal('30.00'),
		)
		self.client.post(reverse('users:order_cancel', args=[order.pk]))
		order.refresh_from_db()
		self.assertEqual(order.status, 'Pending')
		self.assertEqual(
			Product.objects.get(pk=self.product.pk).stock, 7,
			'a refused cancellation must not move stock',
		)
		self.assertFalse(
			OrderAuditLog.objects.filter(
				order=order, action='stock_reversal',
			).exists()
		)

	def test_cancelling_twice_does_not_return_the_stock_twice(self):
		order = self.order(quantity=3, stock=10)
		self.client.post(reverse('users:order_cancel', args=[order.pk]))
		self.assertEqual(Product.objects.get(pk=self.product.pk).stock, 10)
		self.client.post(reverse('users:order_cancel', args=[order.pk]))
		self.assertEqual(
			Product.objects.get(pk=self.product.pk).stock, 10,
			'the second attempt must not hand the same units back again',
		)

	def test_someone_elses_order_is_a_404_and_changes_nothing(self):
		order = self.order(user=self.stranger)
		response = self.client.post(reverse('users:order_cancel', args=[order.pk]))
		self.assertEqual(response.status_code, 404)
		order.refresh_from_db()
		self.assertEqual(order.status, 'Pending')
		self.assertEqual(Product.objects.get(pk=self.product.pk).stock, 7)

	def test_an_anonymous_visitor_is_sent_to_the_login_page(self):
		order = self.order()
		self.client.logout()
		response = self.client.post(reverse('users:order_cancel', args=[order.pk]))
		self.assertEqual(response.status_code, 302)
		self.assertIn('login', response.url)
		order.refresh_from_db()
		self.assertEqual(order.status, 'Pending')

	def test_the_endpoint_is_post_only(self):
		order = self.order()
		response = self.client.get(reverse('users:order_cancel', args=[order.pk]))
		self.assertEqual(response.status_code, 405)
		order.refresh_from_db()
		self.assertEqual(order.status, 'Pending')

	def test_a_guest_order_with_no_account_cannot_be_cancelled(self):
		order = self.order(user=None)
		order.user = None
		order.save(update_fields=['user'])
		response = self.client.post(reverse('users:order_cancel', args=[order.pk]))
		self.assertEqual(response.status_code, 404)

	def test_an_order_that_never_reserved_stock_gains_nothing(self):
		"""An order placed outside the service has no marker. Nothing is given back."""
		order = Order.objects.create(
			store=self.store, user=self.customer, full_name='Buyer',
			phone='0700000000', delivery_address='1 Main Street',
			total=Decimal('30.00'), status='Pending',
		)
		order.items.create(
			product=self.product, quantity=3, price=self.product.price,
		)
		before = Product.objects.get(pk=self.product.pk).stock
		self.client.post(reverse('users:order_cancel', args=[order.pk]))
		order.refresh_from_db()
		self.assertEqual(order.status, 'Cancelled')
		self.assertEqual(Product.objects.get(pk=self.product.pk).stock, before)

	# -- the promise on the page ------------------------------------------

	def test_the_button_is_offered_only_where_the_endpoint_agrees(self):
		pending = self.order(status='Pending')
		processing = self.order(status='Processing')
		shipped = self.order(status='Shipped')
		paid = self.order()
		PaymentTransaction.objects.create(
			order=paid, store=self.store, reference='PS-2', status='success',
			amount=Decimal('30.00'),
		)

		response = self.client.get(reverse('users:order_history'))
		self.assertEqual(response.status_code, 200)
		body = response.content.decode()
		self.assertIn(reverse('users:order_cancel', args=[pending.pk]), body)
		self.assertIn(reverse('users:order_cancel', args=[processing.pk]), body)
		self.assertNotIn(reverse('users:order_cancel', args=[shipped.pk]), body)
		self.assertNotIn(
			reverse('users:order_cancel', args=[paid.pk]), body,
			'a paid order must not be offered a cancel button that will refuse',
		)

	def test_the_both_order_history_pages_offer_the_button(self):
		"""There are two 'My Orders' pages; the policy cannot be true on one and
		a lie on the other."""
		pending = self.order(status='Pending')
		shipped = self.order(status='Shipped')
		for route in ('users:order_history', 'orders:order_history'):
			with self.subTest(page=route):
				response = self.client.get(reverse(route))
				self.assertEqual(response.status_code, 200)
				body = response.content.decode()
				self.assertIn(reverse('users:order_cancel', args=[pending.pk]), body)
				self.assertNotIn(reverse('users:order_cancel', args=[shipped.pk]), body)

	def test_the_rule_and_the_endpoint_read_the_same_question(self):
		"""The rule the button is drawn from is the rule the view enforces."""
		from stores.customer_views import customer_cancellable

		pending = self.order(status='Pending')
		shipped = self.order(status='Shipped')
		paid = self.order()
		PaymentTransaction.objects.create(
			order=paid, store=self.store, reference='PS-3', status='success',
			amount=Decimal('30.00'),
		)
		self.assertEqual(customer_cancellable(pending), (True, ''))
		self.assertEqual(customer_cancellable(shipped)[1], 'shipped')
		self.assertEqual(customer_cancellable(paid)[1], 'paid')
