"""Tests for per-shop delivery pricing.

The contract being pinned down here:

* Each shop prices independently. Two shops can band the same destination
  differently, which is the whole reason delivery became per-shop.
* A shop with no configuration of its own inherits the platform's numbers and
  band ladder, so a new vendor is priceable immediately rather than 500ing at
  checkout.
* A destination whose band was set BY HAND is never reassigned, preserving the
  rule the original single-origin model had.
* A destination with no coordinates still prices when a band was set for it,
  and is unpriceable - not silently mis-banded - when none was.
"""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from products.models import Category, Product
from stores.models import Store
from stores.utils import get_default_store

from .distance import band_for_distance, reassign_bands_from_base, resolve_base_coordinates
from .models import (
    DeliveryLocation,
    DeliveryPricingSettings,
    DeliverySizeRule,
    DeliveryZone,
    StoreDeliveryBand,
    StoreDeliverySettings,
    StoreLocationBand,
)


class FakeItem:
    def __init__(self, product):
        self.product = product


class StoreDeliveryTestCase(TestCase):
	def setUp(self):
		self.User = get_user_model()
		self.owner = self.User.objects.create_user(
			username='deliveryowner', password='password',
		)
		self.product = None

	def make_shop(self, slug, name=None, **kwargs):
		return Store.objects.create(name=name or slug, slug=slug, owner=self.owner, **kwargs)

	def make_product(self, store, size='medium'):
		category, _ = Category.objects.get_or_create(store=store, name='Plants')
		product = Product.objects.create(
			store=store, name='Widget', price=Decimal('100.00'),
			description='d', category=category, stock=50, size=size,
		)
		self.product = product
		return product

	def seed_sizes(self):
		for size, multiplier in [('small', '1.00'), ('medium', '1.30'), ('large', '1.80')]:
            # Size rules are global and already seeded by a migration; make sure
            # the values exist so the assertions below are meaningful.
			rule, created = DeliverySizeRule.objects.get_or_create(
				size=size, defaults={'multiplier': Decimal(multiplier)},
			)
			if not created and rule.multiplier != Decimal(multiplier):
				rule.multiplier = Decimal(multiplier)
				rule.save()


class StoreDeliverySettingsTests(StoreDeliveryTestCase):
	def test_a_new_shop_inherits_the_platform_base_location(self):
		legacy = DeliveryPricingSettings.load()
		shop = self.make_shop('inheritor')
		row = StoreDeliverySettings.for_store(shop)
		self.assertEqual(row.base_state, legacy.base_state)
		self.assertEqual(row.base_lga, legacy.base_lga)
		self.assertEqual(row.base_price, legacy.base_price)

	def test_a_new_shop_inherits_the_platform_band_ladder(self):
		shop = self.make_shop('banded')
		StoreDeliverySettings.for_store(shop)
		self.assertEqual(
			StoreDeliveryBand.objects.filter(store=shop).count(),
			DeliveryZone.objects.count(),
		)
		self.assertTrue(StoreDeliveryBand.objects.filter(store=shop).exists())

	def test_bands_are_not_shared_between_shops(self):
		shop_a = self.make_shop('shopa')
		shop_b = self.make_shop('shopb')
		StoreDeliverySettings.for_store(shop_a)
		StoreDeliverySettings.for_store(shop_b)
		band_a = StoreDeliveryBand.objects.filter(store=shop_a).first()
		band_b = StoreDeliveryBand.objects.filter(store=shop_b).first()
		self.assertNotEqual(band_a.pk, band_b.pk)
		self.assertNotEqual(band_a.store_id, band_b.store_id)

	def test_an_existing_band_set_is_never_overwritten(self):
		shop = self.make_shop('custom')
		row = StoreDeliverySettings.for_store(shop)
		# Destination assignments are PROTECT-linked to bands, and are cleared
		# first: a band that destinations still point at cannot be deleted,
		# which is the integrity rule this test relies on below.
		StoreLocationBand.objects.filter(store=shop).delete()
		StoreDeliveryBand.objects.filter(store=shop).delete()
		StoreDeliveryBand.objects.create(
			store=shop, name='Only Band', multiplier=Decimal('3.00'),
			max_km=None, sort_order=0,
		)
		StoreDeliverySettings.for_store(shop)
		self.assertEqual(
			StoreDeliveryBand.objects.filter(store=shop).count(), 1,
			'for_store must not re-seed a shop that already has bands',
		)


class PerShopPricingTests(StoreDeliveryTestCase):
	def setUp(self):
		super().setUp()
		self.seed_sizes()
		self.store = get_default_store()
		self.product = self.make_product(self.store, size='medium')

	def test_the_default_shop_prices_the_same_as_it_did(self):
		from .services import calculate
		settings_row = StoreDeliverySettings.for_store(self.store)
		settings_row.base_price = Decimal('2000.00')
		settings_row.rounding_step = Decimal('1.00')
		settings_row.save()
		quote = calculate([FakeItem(self.product)], 'Delta', 'Warri South', '', store=self.store)
		self.assertTrue(quote.is_available)
		self.assertEqual(quote.amount, Decimal('2000.00') * quote.zone.multiplier * Decimal('1.30'))

	def test_two_shops_price_the_same_destination_differently(self):
		from .services import calculate
		other = self.make_shop('faraway', name='Faraway')
		product_other = self.make_product(other, size='medium')

		near_settings = StoreDeliverySettings.for_store(self.store)
		near_settings.base_price = Decimal('1000.00')
		near_settings.rounding_step = Decimal('1.00')
		near_settings.save()

		far_settings = StoreDeliverySettings.for_store(other)
		far_settings.base_price = Decimal('4000.00')
		far_settings.rounding_step = Decimal('1.00')
		far_settings.save()
		band = StoreDeliveryBand.objects.filter(store=other).order_by('sort_order', 'id').first()
		band.multiplier = Decimal('2.00')
		band.save()

		a = calculate([FakeItem(self.product)], 'Delta', 'Warri South', '', store=self.store)
		b = calculate([FakeItem(product_other)], 'Delta', 'Warri South', '', store=other)
		self.assertTrue(a.is_available)
		self.assertTrue(b.is_available)
		self.assertNotEqual(a.amount, b.amount)

	def test_an_unknown_destination_is_unavailable_not_wrongly_banded(self):
		from .services import calculate
		quote = calculate(
			[FakeItem(self.product)], 'Nowhere', 'Nowhere LGA', '', store=self.store,
		)
		self.assertFalse(quote.is_available)
		self.assertIsNone(quote.amount)
		self.assertIn('could not match', quote.reason.lower())

	def test_a_band_switched_off_blocks_checkout(self):
		from .services import calculate
		StoreDeliverySettings.for_store(self.store)
		for band in StoreDeliveryBand.objects.filter(store=self.store):
			band.is_available = False
			band.save()
		quote = calculate([FakeItem(self.product)], 'Delta', 'Warri South', '', store=self.store)
		self.assertFalse(quote.is_available)
		self.assertIn('do not deliver', quote.reason.lower())


class BandSelectionTests(StoreDeliveryTestCase):
	def setUp(self):
		super().setUp()
		self.shop = self.make_shop('banded-shop')
		StoreDeliveryBand.objects.filter(store=self.shop).delete()
		self.near = StoreDeliveryBand.objects.create(
			store=self.shop, name='Near', multiplier=Decimal('1.00'),
			max_km=Decimal('20.00'), sort_order=0,
		)
		self.mid = StoreDeliveryBand.objects.create(
			store=self.shop, name='Mid', multiplier=Decimal('1.50'),
			max_km=Decimal('100.00'), sort_order=1,
		)
		self.far = StoreDeliveryBand.objects.create(
			store=self.shop, name='Far', multiplier=Decimal('3.00'),
			max_km=None, sort_order=2,
		)

	def test_the_first_band_whose_edge_covers_the_distance_wins(self):
		self.assertEqual(band_for_distance(Decimal('5'), self.shop).name, 'Near')
		self.assertEqual(band_for_distance(Decimal('20'), self.shop).name, 'Near')
		self.assertEqual(band_for_distance(Decimal('20.1'), self.shop).name, 'Mid')
		self.assertEqual(band_for_distance(Decimal('100'), self.shop).name, 'Mid')
		self.assertEqual(band_for_distance(Decimal('100.1'), self.shop).name, 'Far')

	def test_a_distant_destination_falls_to_the_catch_all_band(self):
		self.assertEqual(band_for_distance(Decimal('5000'), self.shop).name, 'Far')

	def test_bands_are_looked_up_per_shop(self):
		other = self.make_shop('other-bands')
		StoreDeliveryBand.objects.filter(store=other).delete()
		StoreDeliveryBand.objects.create(
			store=other, name='Only Band', multiplier=Decimal('1.00'),
			max_km=None, sort_order=0,
		)
		self.assertEqual(band_for_distance(Decimal('5'), other).name, 'Only Band')


class ManualAssignmentTests(StoreDeliveryTestCase):
	def setUp(self):
		super().setUp()
		self.seed_sizes()
		self.store = get_default_store()
		self.product = self.make_product(self.store, size='medium')
		settings_row = StoreDeliverySettings.for_store(self.store)
		settings_row.base_state = 'Delta'
		settings_row.base_lga = 'Warri South'
		settings_row.base_latitude = None
		settings_row.base_longitude = None
		settings_row.base_price = Decimal('1000.00')
		settings_row.rounding_step = Decimal('1.00')
		settings_row.save()

		self.warri = DeliveryLocation.objects.filter(
			state__iexact='Delta', lga__iexact='Warri South',
		).first()

	def test_a_hand_set_band_is_never_reassigned(self):
		target = StoreDeliveryBand.objects.filter(
			store=self.store, is_available=True,
		).order_by('-sort_order', '-id').first()
		assignment, _ = StoreLocationBand.objects.update_or_create(
			store=self.store, location=self.warri,
			defaults={
				'band': target,
				'zone_source': StoreLocationBand.SOURCE_MANUAL,
				'distance_km': Decimal('1.0'),
			},
		)
		summary = reassign_bands_from_base(self.store)
		assignment.refresh_from_db()
		self.assertEqual(assignment.band_id, target.pk)
		self.assertTrue(assignment.is_manual)
		self.assertGreaterEqual(summary['skipped_manual'], 1)

	def test_reassignment_writes_per_shop_rows_not_global_columns(self):
		original_zone_id = self.warri.zone_id
		reassign_bands_from_base(self.store)
		self.warri.refresh_from_db()
		self.assertEqual(
			self.warri.zone_id, original_zone_id,
			'the global zone column must not be written per shop',
		)
		self.assertTrue(
			StoreLocationBand.objects.filter(store=self.store, location=self.warri).exists()
		)

	def test_a_destination_with_no_coordinates_still_prices_via_its_assignment(self):
		"""A coordinate-less destination must not be stranded.

	 This is the case the old model covered by storing a zone on the location
	 itself. Now the per-(shop, location) assignment plays that role.
		"""
		from .services import calculate

		blank = DeliveryLocation.objects.filter(latitude__isnull=True).first()
		if blank is None:
			self.skipTest('this dataset has no coordinate-less locations')

		target = StoreDeliveryBand.objects.filter(
			store=self.store, is_available=True,
		).order_by('sort_order', 'id').first()
		StoreLocationBand.objects.update_or_create(
			store=self.store, location=blank,
			defaults={
				'band': target,
				'zone_source': StoreLocationBand.SOURCE_MANUAL,
				'distance_km': None,
			},
		)
		quote = calculate([FakeItem(self.product)], blank.state, blank.lga, '', store=self.store)
		self.assertTrue(quote.is_available, quote.reason)
		self.assertIsNotNone(quote.amount)

	def test_a_destination_with_no_coordinates_and_no_assignment_is_unpriceable(self):
		from .services import calculate

		blank = DeliveryLocation.objects.filter(latitude__isnull=True).first()
		if blank is None:
			self.skipTest('this dataset has no coordinate-less locations')
		StoreLocationBand.objects.filter(store=self.store, location=blank).delete()
		quote = calculate([FakeItem(self.product)], blank.state, blank.lga, '', store=self.store)
		self.assertFalse(quote.is_available)
		self.assertIsNone(quote.amount)


class BaseCoordinateTests(StoreDeliveryTestCase):
	def test_coordinates_are_cached_onto_the_settings_row(self):
		store = get_default_store()
		row = StoreDeliverySettings.for_store(store)
		row.base_latitude = None
		row.base_longitude = None
		row.save()
		lat, lon = resolve_base_coordinates(row)
		self.assertIsNotNone(lat)
		self.assertIsNotNone(lon)
		row.refresh_from_db()
		self.assertEqual(row.base_latitude, lat)

	def test_a_shop_with_no_origin_reports_no_coordinates(self):
		shop = self.make_shop('originless')
		row = StoreDeliverySettings.for_store(shop)
		row.base_latitude = None
		row.base_longitude = None
		row.base_state = ''
		row.base_lga = ''
		row.save()
		lat, lon = resolve_base_coordinates(row)
		self.assertIsNone(lat)
		self.assertIsNone(lon)