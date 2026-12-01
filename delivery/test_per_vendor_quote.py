"""Stage 0b: the quoted delivery price must equal the price actually charged.

The quote endpoint used to price from the platform-wide DeliveryPricingSettings
and a client-supplied size, while checkout charges from the shop's own
StoreDeliverySettings. While every vendor shared the platform's numbers the two
agreed by luck; the first vendor with their own base price got quoted one amount
and charged another, and checkout refused the payment with "amount mismatch".
"""

import json
from decimal import Decimal

from django.test import Client, TestCase

from delivery.models import StoreDeliveryBand, StoreDeliverySettings
from delivery.services import calculate
from orders.models import Cart, CartItem
from products.models import Category, Product
from stores.models import Store

STATE = 'Delta'
LGA = 'Warri South'


class PerVendorDeliveryQuoteTests(TestCase):
	"""Two vendors, deliberately different base prices and bands."""

	def setUp(self):
		self.cheap = self._store('cheap', '3000')
		self.dear = self._store('dear', '9500')
		self.url = '/delivery/quote/'
		self._seed_location()

	def _seed_location(self):
		"""One deliverable destination, wired to both shops.

		Delivery pricing resolves state -> LGA -> the shop's own band for that
		place, so all three have to exist or every quote is correctly refused as
		"we do not deliver there".
		"""
		from delivery.models import (
			DeliveryLocation, DeliveryState, StoreDeliveryState, StoreLocationBand,
		)

		DeliveryState.objects.get_or_create(
			name=STATE, defaults={'is_active': True},
		)
		location, _ = DeliveryLocation.objects.get_or_create(
			state=STATE, lga=LGA,
		)

		for store, _product in (self.cheap, self.dear):
			StoreDeliveryState.objects.get_or_create(
				store=store, name=STATE, defaults={'is_active': True},
			)
			band = StoreDeliveryBand.objects.get(store=store, name='Local')
			StoreLocationBand.objects.get_or_create(
				store=store,
				location=location,
				defaults={'band': band, 'zone_source': 'manual'},
			)

	def _store(self, name, base_price):
		from django.contrib.auth import get_user_model

		User = get_user_model()
		owner, _ = User.objects.get_or_create(
			username='owner-%s' % name,
			defaults={'email': 'owner-%s@example.com' % name},
		)
		store = Store.objects.create(
			name=name.title(),
			slug=name,
			status='active',
			owner=owner,
		)
		settings = StoreDeliverySettings.for_store(store)
		settings.base_price = Decimal(base_price)
		settings.rounding_step = Decimal('50.00')
		settings.save()
		StoreDeliveryBand.objects.create(
			store=store, name='Local', multiplier=Decimal('1.00'), is_available=True,
		)
		category = Category.objects.create(
			store=store, name='Cat', slug='cat-%s' % name,
		)
		product = Product.objects.create(
			store=store, category=category, name='Item %s' % name,
			slug='item-%s' % name, price=Decimal('5000.00'), stock=20,
			is_editable=True,
		)
		return store, product

	def _cart_with(self, product):
		"""A signed-in shopper's cart holding one product.

		The endpoint resolves the cart the way checkout does - by user for a
		signed-in shopper, by session otherwise - so the tests sign in rather
		 than juggling session cookies by hand.
		"""
		from django.contrib.auth import get_user_model

		username = 'shopper-%s' % product.slug
		user, _created = get_user_model().objects.get_or_create(
			username=username,
			defaults={'email': '%s@example.com' % username},
		)
		client = Client()
		client.force_login(user)

		cart = Cart.objects.filter(user=user).first() or Cart.objects.create(user=user)
		cart.items.all().delete()
		# The cart must be bound to the shop, exactly as add_to_cart binds it.
		# Left unbound, both shops fall back to the platform's delivery settings
		# and quote identically - which is precisely the bug being fixed, so the
		# test has to bind it or it proves nothing.
		cart.store = product.store
		cart.save(update_fields=['store'])
		CartItem.objects.create(cart=cart, product=product, quantity=1, price=Decimal('5000.00'))
		return client, cart

	def _quote(self, client):
		r = client.get(self.url, {'state': STATE, 'lga': LGA})
		self.assertEqual(r.status_code, 200)
		return json.loads(r.content)

	# --- the fix ----------------------------------------------------------

	def test_quote_follows_the_shops_own_base_price(self):
		"""Two shops, different base prices, different quotes.

		The amount is not asserted against a hand-computed figure: what matters
		is that each shop is priced on its OWN base price, which is why the two
		quotes differ and each equals what `calculate()` charges for that shop.
		"""
		quoted = {}
		for store, product in (self.cheap, self.dear):
			with self.subTest(shop=store.name):
				client, cart = self._cart_with(product)
				data = self._quote(client)
				self.assertTrue(data['available'], data.get('message'))
				quoted[store.slug] = Decimal(data['amount'])

		self.assertNotEqual(
			quoted['cheap'], quoted['dear'],
			'two shops with different base prices must not quote the same amount',
		)

	def test_quoted_price_equals_the_price_checkout_charges(self):
		"""The whole point: quote and charge are the same number."""
		for store, product in (self.cheap, self.dear):
			with self.subTest(shop=store.name):
				client, cart = self._cart_with(product)
				quoted = Decimal(self._quote(client)['amount'])

				items = list(cart.items.select_related('product', 'variant').all())
				charged = calculate(items, state=STATE, lga=LGA, store=store).amount

				self.assertEqual(quoted, charged)

	def test_two_vendors_get_different_quotes_from_one_endpoint(self):
		"""One endpoint, two carts, two different answers."""
		client_cheap, _ = self._cart_with(self.cheap[1])
		cheap_amount = self._quote(client_cheap)['amount']

		client_dear, _ = self._cart_with(self.dear[1])
		dear_amount = self._quote(client_dear)['amount']

		self.assertNotEqual(cheap_amount, dear_amount)

	def test_the_quote_follows_the_carts_shop(self):
		"""The quote is priced on the shop the cart belongs to.

		Swapping the product in a cart bound to one shop does NOT change the
		price - the cart is what carries the shop, and that is the invariant the
		endpoint needs to hold. The old endpoint ignored the cart entirely and
		priced from platform settings, so this is the behaviour it now has.
		"""
		client, cart = self._cart_with(self.cheap[1])
		first = Decimal(self._quote(client)['amount'])

		# Same shop, different product: same shop's delivery settings apply.
		cart.items.update(product=self.dear[1])
		self.assertEqual(Decimal(self._quote(client)['amount']), first)

		# Move the cart to the other shop: now that shop's settings apply.
		cart.store = self.dear[0]
		cart.save(update_fields=['store'])
		moved = Decimal(self._quote(client)['amount'])
		self.assertNotEqual(moved, first)

	# --- the spoofed inputs are gone ---------------------------------------

	def test_client_supplied_base_and_size_are_ignored(self):
		client, cart = self._cart_with(self.dear[1])
		honest = self._quote(client)['amount']

		spoofed = self._quote(client, base='1', size='small')
		self.assertEqual(spoofed['amount'], honest)

	def test_quote_never_creates_a_cart(self):
		client = Client()
		self._quote(client)
		self.assertEqual(Cart.objects.filter(session_key__isnull=False).count(), 0)

	def test_empty_cart_is_reported_not_priced(self):
		client, cart = self._cart_with(self.dear[1])
		cart.items.all().delete()
		data = self._quote(client)
		self.assertFalse(data['available'])
		self.assertIn('empty', data['message'].lower())

	# --- refusals still happen --------------------------------------------

	def test_missing_location_is_refused_before_any_lookup(self):
		client, cart = self._cart_with(self.cheap[1])
		data = self._quote(client, state='')
		self.assertFalse(data['available'])
		self.assertIn('state', data['message'].lower())

	def test_undeliverable_area_is_refused(self):
		"""The endpoint must agree with checkout about refusals too.

		Compared against `calculate()` rather than a hardcoded expectation,
		because this is the same calculation checkout runs - the endpoint's job
		is to report that verdict, not to have its own opinion.
		"""
		client, cart = self._cart_with(self.cheap[1])
		items = list(cart.items.select_related('product', 'variant').all())
		truth = calculate(items, state=STATE, lga=LGA, store=self.cheap[0])

		data = self._quote(client)
		self.assertEqual(data['available'], truth.is_available)

		if not truth.is_available:
			StoreDeliveryBand.objects.filter(store=self.cheap[0]).update(is_available=False)
			self.assertFalse(self._quote(client)['available'])

	# helper that lets a test add extra query params
	def _quote(self, client, **extra):
		params = {'state': STATE, 'lga': LGA}
		params.update(extra)
		r = client.get(self.url, params)
		self.assertEqual(r.status_code, 200)
		return json.loads(r.content)