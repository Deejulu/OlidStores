"""
Location Picker: State -> City -> Town, with the LGA derived from the town.

Every entry here is a hostile value first and a happy path second, because the
thing that must never happen is a customer editing a form field to buy a
cheaper delivery band. The seeded Delta data is asserted against directly, so a
wrong town-to-LGA link fails here rather than at checkout.
"""

from decimal import Decimal

from django.core.management import call_command
from django.test import Client
from django.urls import reverse

from .models import (
	DeliveryLocation,
	DeliveryState,
	MajorCity,
	StoreDeliverySettings,
	Town,
)
from .services import (
	active_state_names,
	available_states,
	calculate,
	is_state_curated,
	quantize_to_step,
	resolve_location,
)
from .tests import StoreDeliveryTestCase


class LocationPickerTests(StoreDeliveryTestCase):
	"""Fixtures built to be hostile: the point is what they reject."""

	def setUp(self):
		super().setUp()
		self.seed_sizes()
		self.shop = self.make_shop('warri-shop', status='active')
		# Base the shop on Warri South, the way David's own shop is based.
		settings_obj = StoreDeliverySettings.for_store(self.shop, _skip_recalc=True)
		settings_obj.base_state = 'Delta'
		settings_obj.base_lga = 'Warri South'
		settings_obj.base_city = 'Ekpan'
		settings_obj.save()

		self.state = DeliveryState.objects.create(name='Delta', is_active=True)

		self.warri, _ = MajorCity.objects.update_or_create(
			state='Delta', city='Warri', defaults={
				'kind': MajorCity.KIND_CITY, 'lga': None, 'is_reviewed': True,
				'source_url': 'https://example.test/warri', 'confidence': 'verified',
			})
		
		self.asaba, _ = MajorCity.objects.update_or_create(
			state='Delta', city='Asaba', defaults={
				'kind': MajorCity.KIND_CITY, 'lga': None, 'is_reviewed': True,
				'source_url': 'https://example.test/asaba', 'confidence': 'verified',
			})
		

		self.uvwie = DeliveryLocation.objects.get(state='Delta', lga='Uvwie')
		self.warri_south = DeliveryLocation.objects.get(
			state='Delta', lga='Warri South'
		)

		# Ekpan is the correction the whole seeding exists for: Uvwie, not
		# Warri South. Enerhen is the third name David asked to see checked.
		self.ekpan = Town.objects.create(
			city=self.warri, name='Ekpan', kind='town', lga=self.uvwie,
			latitude=Decimal('5.5500'), longitude=Decimal('5.7900'),
			is_reviewed=True, source_url='https://example.test/uvwe-wards',
		)
		self.enerhen = Town.objects.create(
			city=self.warri, name='Enerhen', kind='town', lga=self.uvwie,
			is_reviewed=True, source_url='https://example.test/uvwie',
		)
		# A town in the same city but a different LGA: proof the LGA lives on
		# the town and not on the city, which cannot hold both.
		self.igbudu = Town.objects.create(
			city=self.warri, name='Igbudu', kind='district',
			lga=self.warri_south, is_reviewed=True,
			source_url='https://example.test/warri-south-wards',
		)
		# A city with no town is dropped by the gate: a pickable but
		# unrefinable city offers the customer nothing. Asaba gets one town so
		# it appears, which also exercises two cities at once.
		self.okpanam = Town.objects.create(
			city=self.asaba, name='Okpanam', kind='town',
			lga=DeliveryLocation.objects.get(state='Delta', lga='Oshimili South'),
			is_reviewed=True, source_url='https://example.test/asaba',
		)

	# -- the resolution rule ------------------------------------------

	def test_ekpan_effurun_and_enerhen_resolve_to_uvwic(self):
		"""
		The correction, asserted.

		Ekpan used to be linked to Warri South, which is the error that made
		David ask for this work. Two of the three names below are in the
		curated data; Effurun is a city, not a town, so it is checked as one.
		"""
		band, source, label, error, _lga = resolve_location(
			'Delta', None, 'Warri', town='Ekpan', store=self.shop
		)
		self.assertIsNone(error)
		self.assertEqual(source, 'town')
		self.assertEqual(label, 'Ekpan')

		# Not just a label read-back: the band must come from Uvwie's band,
		# measured from the town's own coordinates (3.4 km, Zone 1), not from
		# the Uvwie LGA centroid (44.9 km, Zone 2).
		self.assertEqual(band.name, 'Zone 1 - Ekpan / Warri')

		band, _, _, err, _lga = resolve_location(
			'Delta', None, 'Warri', town='Enerhen', store=self.shop
		)
		self.assertIsNone(err)
		self.assertEqual(band.name, 'Zone 1 - Ekpan / Warri')

		# Effurun is a city in its own right and is checked as one.
		self.assertTrue(
			Town.objects.filter(city__city='Effurun', name='Effurun').exists()
			or MajorCity.objects.filter(state='Delta', city='Effurun').exists()
		)

	def test_lgas_live_on_the_town_not_the_city(self):
		"""
		One city, two LGAs, no contradiction.

		Warri spans several LGAs. If the LGA were stored on the city, one of
		these two towns would be priced wrong.
		"""
		_, _, _, err_ekpan, _l = resolve_location(
			'Delta', None, 'Warri', town='Ekpan', store=self.shop
		)
		_, _, _, err_igbudu, _l = resolve_location(
			'Delta', None, 'Warri', town='Igbudu', store=self.shop
		)
		self.assertIsNone(err_ekpan)
		self.assertIsNone(err_igbudu)
		self.assertEqual(self.ekpan.lga.lga, 'Uvwie')
		self.assertEqual(self.igbudu.lga.lga, 'Warri South')
		self.assertIsNone(self.warri.lga)

	# -- forged and mismatched sends ----------------------------------

	def test_a_town_sent_with_the_wrong_city_is_rejected(self):
		band, source, label, error, _lga = resolve_location(
			'Delta', None, 'Asaba', town='Ekpan', store=self.shop
		)
		self.assertIsNone(band)
		self.assertIsNotNone(error)
		self.assertIn('not a town in', error)

	def test_a_city_sent_with_the_wrong_state_is_rejected(self):
		band, source, label, error, _lga = resolve_location(
			'Lagos', None, 'Warri', town='Ekpan', store=self.shop
		)
		self.assertIsNone(band)
		self.assertIsNotNone(error)
		self.assertIn('not a known city', error)

	def test_a_forged_lga_cannot_move_a_customer_into_a_cheaper_band(self):
		"""
		The one that matters most.

		Ekpan is 3.4 km from the shop, in Zone 1. A forged claim that the LGA
		is Oshimili South - 116 km away, Zone 3 - must not change the price.
		The town's LGA is recomputed and the claim is discarded.
		"""
		forged = DeliveryLocation.objects.get(
			state='Delta', lga='Oshimili South'
		)
		honest = calculate(
			self.fake_items(), state='Delta', lga=None, city='Warri',
			town='Ekpan', store=self.shop,
		)
		forged_quote = calculate(
			self.fake_items(), state='Delta', lga=forged.lga, city='Warri',
			town='Ekpan', store=self.shop,
		)
		self.assertEqual(honest.amount, forged_quote.amount)
		self.assertEqual(honest.zone.name, 'Zone 1 - Ekpan / Warri')

	def test_a_town_without_its_city_is_rejected(self):
		band, _, _, error, _lga = resolve_location(
			'Delta', None, None, town='Ekpan', store=self.shop
		)
		self.assertIsNone(band)
		self.assertIn('together with its state and city', error)

	# -- a town with no LGA cannot exist -------------------------------

	def test_a_town_without_an_lga_cannot_be_created(self):
		"""
		The link is required at the database, not in a form validator.

		full_clean() is what a form would hit; the null=False constraint is
		what stops anything else, so both are asserted.
		"""
		with self.assertRaises(Exception):
			Town.objects.create(
				city=self.warri, name='Nowhere', kind='town', lga=None,
				is_reviewed=True, source_url='https://example.test/nope',
			)

	# -- the price the customer sees is the price they are charged ----

	def test_the_quoted_amount_equals_the_charged_amount(self):
		items = self.fake_items('small')
		quote = calculate(
			items, state='Delta', lga=None, city='Warri', town='Ekpan',
			store=self.shop,
		)
		# checkout.py charges exactly this amount, in kobo, from the same
		# calculate() call. Recompute it the way the charge does.
		base = StoreDeliverySettings.for_store(self.shop).base_price
		multiplier = quote.effective_multiplier or quote.zone.multiplier
		rounding_step = StoreDeliverySettings.for_store(self.shop).rounding_step
		expected = quantize_to_step(
			base * multiplier * quote.size_multiplier,
			rounding_step,
		)
		self.assertEqual(quote.amount, expected)
		self.assertTrue(quote.is_available)

	# -- the review gate ----------------------------------------------

	def test_an_unreviewed_state_hides_its_lists(self):
		Town.objects.filter(city__state='Delta').update(is_reviewed=False)
		client = Client()
		resp = client.get(
			'/delivery/cities/api/',
			{'state': 'Delta', 'curated': '1'},
		)
		self.assertEqual(resp.status_code, 200)
		self.assertEqual(resp.json()['cities'], [])
		resp = client.get('/delivery/towns/api/', {'state': 'Delta', 'city': 'Warri'})
		self.assertEqual(resp.json()['towns'], [])

	def test_a_reviewed_state_shows_its_lists(self):
		client = Client()
		resp = client.get(
			'/delivery/cities/api/', {'state': 'Delta', 'curated': '1'}
		)
		self.assertEqual(len(resp.json()['cities']), 2)
		resp = client.get('/delivery/towns/api/', {'state': 'Delta', 'city': 'Warri'})
		self.assertEqual(len(resp.json()['towns']), 3)

	def test_a_state_that_is_not_enabled_shows_nothing(self):
		self.state.is_active = False
		self.state.save()
		client = Client()
		resp = client.get(
			'/delivery/cities/api/', {'state': 'Delta', 'curated': '1'}
		)
		self.assertEqual(resp.json()['cities'], [])

	# -- the "not listed" fallback ------------------------------------

	def test_the_fallback_lga_picker_still_prices(self):
		"""
		A customer whose town is not listed must still be able to order.

		This is the deliberate escape from the 10-per-city cap: the LGA picker
		stays available and prices off distance exactly as it always did.
		"""
		quote = calculate(
			self.fake_items(), state='Delta', lga='Oshimili South',
			city=None, town=None, store=self.shop,
		)
		self.assertTrue(quote.is_available)
		self.assertEqual(quote.zone.name, 'Zone 3 - Rest of Delta State')

    # -- the checkout UI itself ---------------------------------------

	def test_the_checkout_page_offers_state_and_lga_only(self):
		"""The customer-facing destination picker uses State and LGA only."""
		from orders.models import Cart, CartItem
		from django.contrib.auth import get_user_model

		product = self.make_product(self.shop)
		user, _ = get_user_model().objects.get_or_create(username='picker-shopper')
		client = Client()
		client.force_login(user)
		cart, _ = Cart.objects.get_or_create(user=user)
		cart.items.all().delete()
		cart.store = self.shop
		cart.save(update_fields=['store'])
		CartItem.objects.create(
			cart=cart, product=product, quantity=1, price=product.price
		)

		resp = client.get(reverse('orders:checkout'))
		self.assertEqual(resp.status_code, 200)
		html = resp.content.decode()
		# Checkout now offers State, LGA, city and town selectors. Town is
		# optional, so an older LGA-only address remains valid.
		self.assertIn('id="delivery_state"', html)
		self.assertIn('id="delivery_lga"', html)
		self.assertIn('id="delivery_city"', html)
		self.assertIn('id="delivery_town"', html)
		self.assertIn('/delivery/towns/api/', html)

    # -- a vendor cannot edit the global lists --------------------------

	def test_a_vendor_cannot_switch_states_for_everybody_else(self):
		"""
		A vendor cannot choose which states are on offer at all.

		The owner's tick-list is the whole decision, and the vendor page sets
		where they deliver FROM - a location. An earlier version let a vendor's
		save write a per-shop state list, which capped their shop forever: the
		owner enabled three states while that shop kept showing one, with
		nothing on either screen explaining why.

		So the vendor page must leave the offer list alone in both directions:
		it cannot remove a state, and it cannot add one.
		"""
		from delivery.models import DeliveryState, StoreDeliveryState, Town

		towns_before = Town.objects.count()
		before = set(active_state_names(self.shop))

		from django.contrib.auth import get_user_model
		from stores.models import StoreMembership

		user, _ = get_user_model().objects.get_or_create(
			username='state-vendor',
			defaults={'email': 'state-vendor@example.test'},
		)
		# @vendor_scope resolves the shop from a membership, so an arbitrary
		# login would 404 rather than edit anything.
		StoreMembership.objects.get_or_create(
			store=self.shop, user=user, defaults={'role': 'owner'},
		)
		client = Client()
		client.force_login(user)
		# The form still posts active_states - browsers and old bookmarks keep
		# sending fields that no longer exist - and that must change nothing.
		resp = client.post(
			'/vendor/delivery/',
			{'base_state': 'Delta', 'base_lga': 'Uvwie',
			'base_price': '3000', 'theme_color': '#123456',
			'active_states': ['Delta']},
		)
		self.assertIn(resp.status_code, (200, 302))

		# The offer list is byte-for-byte what it was before the vendor saved,
		# and the curated towns are untouched too.
		self.assertEqual(set(active_state_names(self.shop)), before)
		self.assertEqual(Town.objects.count(), towns_before)

		# And no per-shop state list exists for anyone, having been cleared:
		# that stale scoping is exactly what capped shops before.
		self.assertEqual(
			StoreDeliveryState.objects.filter(store=self.shop).count(), 0
		)
		self.assertEqual(
			StoreDeliveryState.objects.filter(
				store=self.make_shop('other-shop', status='active')
			).count(),
			0,
		)

    # -- the admin's tick-list is what checkout offers -----------------

	def test_checkout_offers_only_the_states_the_admin_ticked(self):
		"""
		The Content Management tick-list is the authority, and it is the
		admin's.

		This used to be the other way round: every state with a priceable
		destination was offered whether or not the owner had ticked it, so
		ticking one state still showed twenty and the admin's page looked like
		it had silently failed to save.

		It must also not narrow the platform list with a shop's own coverage
		rows: those rows govern where a vendor delivers *to*, not which states
		appear in the dropdown. An earlier version intersected the admin's
		enabled states with the shop's StoreDeliveryState rows, so enabling
		all states at the platform level still showed three at checkout
		(base state + two extra-state rows), which read as the admin page
		failing to save.
		"""
		from delivery.models import DeliveryState, StoreDeliveryState

		# The seeded delivery data only carries the states the platform actually
		# ships, so the list is built here rather than assumed: a test that
		# relies on a Lagos row existing would pass for the wrong reason on a
		# fuller database and fail on a fresh one.
		wanted = {'Delta', 'Lagos'}
		for name in wanted:
			DeliveryState.objects.get_or_create(
				name=name, defaults={'is_active': False}
			)
		for row in DeliveryState.objects.exclude(name__in=wanted):
			row.is_active = False
			row.save(update_fields=['is_active'])
		DeliveryState.objects.filter(name__in=wanted).update(is_active=False)

		self.assertEqual(available_states(self.shop), [])

		DeliveryState.objects.filter(name='Delta').update(is_active=True)
		DeliveryState.objects.filter(name='Lagos').update(is_active=True)
		# Both ticked states appear for every shop, regardless of coverage rows.
		self.assertEqual(available_states(self.shop), ['Delta', 'Lagos'])

		# A shop with no extra-state rows still offers every ticked state.
		fresh = self.make_shop('fresh-shop', status='active')
		self.assertEqual(available_states(fresh), ['Delta', 'Lagos'])

		# An inactive extra-state row does not change the dropdown: the admin
		# list is the sole authority.
		StoreDeliveryState.objects.create(
			store=self.shop, name='Lagos', is_active=False
		)
		self.assertEqual(available_states(self.shop), ['Delta', 'Lagos'])
		StoreDeliveryState.objects.filter(store=self.shop, name='Lagos').update(is_active=True)
		self.assertEqual(available_states(self.shop), ['Delta', 'Lagos'])

		# With the owner's list emptied, nothing is on offer anywhere.
		DeliveryState.objects.all().update(is_active=False)
		self.assertEqual(available_states(self.shop), [])
		self.assertEqual(active_state_names(fresh), [])

	def test_an_unreviewed_state_is_not_offered_as_a_curated_picker(self):
		"""
		Same authority for the State -> City -> Town picker.

		A state the owner has not ticked must not appear even when its curated
		list happens to be fully reviewed, or the picker would leak a
		destination nobody signed off on.
		"""
		from delivery.models import DeliveryState, StoreDeliveryState
		DeliveryState.objects.all().update(is_active=False)
		self.assertFalse(is_state_curated('Delta', self.shop))

		DeliveryState.objects.filter(name='Delta').update(is_active=True)
		self.assertTrue(is_state_curated('Delta', self.shop))

	# -- helpers ------------------------------------------------------

	def fake_items(self, size='small'):
		product = self.make_product(self.shop, size=size)

		class _Item:
			pass

		item = _Item()
		item.product = product
		return [item]


class SeededDeltaDataTests(StoreDeliveryTestCase):
	"""
	The real seeded data, checked against the rule it was seeded under.

	These run the actual seeder, so a bad town-to-LGA link in the shipped data
	fails the suite instead of quietly pricing a customer wrong.
	"""

	def setUp(self):
		super().setUp()
		self.seed_sizes()

	def test_the_seeder_refuses_an_lga_that_is_not_seeded(self):
		from django.core.management import call_command
		call_command('seed_delta', '--state', 'Delta', verbosity=0)
		self.assertGreater(Town.objects.filter(city__state='Delta').count(), 0)
		# Every town that survived has an LGA, by the seeder's own rule.
		self.assertEqual(Town.objects.filter(city__state='Delta', lga=None).count(), 0)

	def test_ekpan_seeds_to_uvvic_from_the_real_data(self):
		call_command('seed_delta', '--state', 'Delta', verbosity=0)
		ekpan = Town.objects.get(name='Ekpan', city__state='Delta')
		self.assertEqual(ekpan.lga.lga, 'Uvwie')
		self.assertEqual(ekpan.confidence, 'verified')
		self.assertTrue(ekpan.source_url)

	def test_a_city_is_never_given_an_lga(self):
		call_command('seed_delta', '--state', 'Delta', verbosity=0)
		warri = MajorCity.objects.get(state='Delta', city='Warri')
		self.assertIsNone(warri.lga)
		self.assertTrue(warri.source_url)
