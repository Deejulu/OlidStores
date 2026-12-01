"""Tests for vendor write paths and the two-tier content model.

The load-bearing test in here is the tamper one. Hiding an admin-only control in
a template is not authorisation; the view has to refuse it even when the field
is posted by hand. Every admin-only field is posted directly and checked.
"""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from products.models import Category, Product

from stores.models import Store, StoreMembership, StoreMembershipRole, StoreStatus

from .vendor_write_views import ADMIN_ONLY_FIELDS


class VendorWriteTestCase(TestCase):
	def setUp(self):
		self.User = get_user_model()
		self.root = self.User.objects.create_superuser(
			username='lwroot', password='pw', email='lwroot@example.com',
		)
		self.vendor = self.User.objects.create_user(username='lwvendor', password='pw')
		self.outsider = self.User.objects.create_user(username='lwoutsider', password='pw')

		self.shop = Store.objects.create(
			name='Write Shop', slug='write-shop', owner=self.vendor,
			status=StoreStatus.ACTIVE,
			bank_name='Test Bank', bank_code='058', account_number='1234567890',
			account_holder_name='Write Vendor', is_listed_in_catalog=True,
		)
		self.rival = Store.objects.create(
			name='Rival Write Shop', slug='rival-write-shop', owner=self.vendor,
			status=StoreStatus.ACTIVE,
		)
		StoreMembership.objects.create(
			user=self.vendor, store=self.shop, role=StoreMembershipRole.OWNER,
		)
		StoreMembership.objects.create(
			user=self.vendor, store=self.rival, role=StoreMembershipRole.OWNER,
		)
		self.cat = Category.objects.create(store=self.shop, name='Write Cat')
		self.rival_cat = Category.objects.create(store=self.rival, name='Rival Cat')
		self.product = Product.objects.create(
			store=self.shop, name='Writable Widget', price=Decimal('100.00'),
			description='d', category=self.cat, stock=10, size='medium',
		)
		self.rival_product = Product.objects.create(
			store=self.rival, name='Rival Widget', price=Decimal('999.00'),
			description='d', category=self.rival_cat, stock=99,
		)
		self.client.force_login(self.vendor)

	def product_payload(self, **overrides):
		payload = {
			'name': 'Brand New Widget',
			'description': 'A description.',
			'price': '250.00',
			'stock': '5',
			'reorder_level': '2',
			'category': self.cat.pk,
			'size': 'medium',
		}
		payload.update(overrides)
		return payload


@override_settings(VENDOR_MODE=True)
class ProductWriteTests(VendorWriteTestCase):
	def test_a_vendor_can_create_a_product_in_their_shop(self):
		response = self.client.post(
			reverse('stores_vendor:product_create'), self.product_payload()
		)
		self.assertEqual(response.status_code, 302)
		product = Product.objects.get(name='Brand New Widget')
		self.assertEqual(product.store_id, self.shop.pk)

	def test_a_vendor_can_edit_their_own_product(self):
		self.client.post(
			reverse('stores_vendor:product_edit', args=[self.product.id]),
			self.product_payload(name='Renamed Widget'),
		)
		self.product.refresh_from_db()
		self.assertEqual(self.product.name, 'Renamed Widget')

	def test_a_vendor_cannot_edit_another_shops_product(self):
		response = self.client.post(
			reverse('stores_vendor:product_edit', args=[self.rival_product.id]),
			self.product_payload(name='Hijacked'),
		)
		self.assertEqual(response.status_code, 404)
		self.rival_product.refresh_from_db()
		self.assertEqual(self.rival_product.name, 'Rival Widget')

	def test_a_vendor_cannot_delete_another_shops_product(self):
		response = self.client.post(
			reverse('stores_vendor:product_delete', args=[self.rival_product.id]),
		)
		self.assertEqual(response.status_code, 404)
		self.assertTrue(Product.objects.filter(pk=self.rival_product.pk).exists())

	def test_a_vendor_can_delete_their_own_product(self):
		self.client.post(
			reverse('stores_vendor:product_delete', args=[self.product.id]),
		)
		self.assertFalse(Product.objects.filter(pk=self.product.pk).exists())

	def test_an_outsider_gets_nowhere(self):
		self.client.force_login(self.outsider)
		for name in ('product_create', 'product_edit', 'product_delete'):
			args = () if name == 'product_create' else (self.product.id,)
			response = self.client.get(reverse(f'stores_vendor:{name}', args=args))
			self.assertNotEqual(response.status_code, 200)

	def test_delete_needs_confirmation_not_a_bare_get(self):
		response = self.client.get(
			reverse('stores_vendor:product_delete', args=[self.product.id])
		)
		self.assertEqual(response.status_code, 200)
		self.assertTrue(Product.objects.filter(pk=self.product.pk).exists())


@override_settings(VENDOR_MODE=True)
class AdminOnlyFieldTests(VendorWriteTestCase):
	"""A hand-crafted POST must not be able to set an admin-only field."""

	def test_a_vendor_cannot_create_a_product_in_another_shop_by_posting_its_id(self):
		self.client.post(
			reverse('stores_vendor:product_create'),
			self.product_payload(store=self.rival.pk),
		)
		product = Product.objects.get(name='Brand New Widget')
		self.assertEqual(product.store_id, self.shop.pk)

	def test_a_vendor_cannot_mark_their_own_product_as_sample(self):
		self.client.post(
			reverse('stores_vendor:product_edit', args=[self.product.id]),
			self.product_payload(is_sample='on'),
		)
		self.product.refresh_from_db()
		self.assertFalse(self.product.is_sample)

	def test_a_vendor_cannot_toggle_is_editable(self):
		"""It is the sample-data protection flag, so it is platform-owned."""
		self.client.post(
			reverse('stores_vendor:product_edit', args=[self.product.id]),
			self.product_payload(is_editable=''),
		)
		self.product.refresh_from_db()
		self.assertTrue(self.product.is_editable)

	def test_a_vendor_cannot_change_their_shops_status(self):
		self.client.post(
			reverse('stores_vendor:content'), {'status': 'suspended'},
		)
		self.shop.refresh_from_db()
		self.assertEqual(self.shop.status, StoreStatus.ACTIVE)

	def test_a_vendor_cannot_change_their_payout_account(self):
		self.client.post(
			reverse('stores_vendor:content'),
			{'account_number': '9999999999', 'bank_name': 'Attacker Bank'},
		)
		self.shop.refresh_from_db()
		self.assertEqual(self.shop.account_number, '1234567890')
		self.assertEqual(self.shop.bank_name, 'Test Bank')

	def test_a_vendor_cannot_set_a_commission_rate(self):
		self.client.post(
			reverse('stores_vendor:content'), {'commission_rate': '90'},
		)
		from .settings import commission_rate
		self.assertNotEqual(commission_rate(), Decimal('90'))

	def test_every_admin_only_field_is_rejected_on_content_save(self):
		for field in ADMIN_ONLY_FIELDS:
			self.client.post(reverse('stores_vendor:content'), {field: 'tampered'})
		self.shop.refresh_from_db()
		self.assertEqual(self.shop.status, StoreStatus.ACTIVE)
		self.assertEqual(self.shop.account_number, '1234567890')
		self.assertEqual(self.shop.bank_name, 'Test Bank')

	def test_every_admin_only_field_is_rejected_on_product_save(self):
		for field in ADMIN_ONLY_FIELDS:
			self.client.post(
				reverse('stores_vendor:product_edit', args=[self.product.id]),
				self.product_payload(**{field: 'tampered'}),
			)
		self.product.refresh_from_db()
		self.assertEqual(self.product.store_id, self.shop.pk)
		self.assertFalse(self.product.is_sample)

	def test_the_admin_only_list_is_not_rendered_as_a_control(self):
		response = self.client.get(reverse('stores_vendor:content'))
		body = response.content.decode()
		self.assertNotIn('name="commission_rate"', body)
		self.assertNotIn('name="account_number"', body)
		self.assertNotIn('name="custom_domain"', body)
		self.assertNotIn('name="status"', body)


@override_settings(VENDOR_MODE=True)
class ContentWriteTests(VendorWriteTestCase):
	def test_a_vendor_can_save_their_shop_name_and_contact_details(self):
		"""The two things a vendor owns: what the shop is called, how to reach it."""
		self.client.post(reverse('stores_vendor:content'), {
			'name': 'Write Shop Renamed',
			'contact_email': 'hello@write-shop.example',
			'contact_phone': '+2348000000000',
		})
		self.shop.refresh_from_db()
		self.assertEqual(self.shop.name, 'Write Shop Renamed')
		self.assertEqual(self.shop.contact_email, 'hello@write-shop.example')
		self.assertEqual(self.shop.contact_phone, '+2348000000000')

	def test_customer_facing_prose_is_not_writable_by_a_vendor(self):
		"""Platform content, rejected rather than quietly ignored.

		The fields are not in the form, and a POST that carries them anyway is
		refused with an explanation. Nothing is saved, including the contact
		details in the same payload, so a partial write cannot half-apply.
		"""
		self.client.post(reverse('stores_vendor:content'), {
			'contact_email': 'hello@write-shop.example',
			'tagline': 'Plants and pots',
			'about': 'We have grown since 2019.',
			'return_policy': '30 days, unopened.',
		})
		self.shop.refresh_from_db()
		self.assertEqual(self.shop.tagline, '')
		self.assertEqual(self.shop.about, '')
		self.assertEqual(self.shop.return_policy, '')
		self.assertEqual(
			self.shop.contact_email, '',
			'a refused submission must not save the fields that were allowed',
		)

	def test_contact_details_are_opt_in(self):
		self.client.post(reverse('stores_vendor:content'), {
			'contact_email': 'hello@write-shop.example',
		})
		self.shop.refresh_from_db()
		self.assertEqual(self.shop.contact_email, 'hello@write-shop.example')
		self.assertFalse(self.shop.show_contact_email, 'publishing must be explicit')

	def test_publishing_contact_details_is_a_separate_act(self):
		self.client.post(reverse('stores_vendor:content'), {
			'contact_email': 'hello@write-shop.example',
			'show_contact_email': 'on',
		})
		self.shop.refresh_from_db()
		self.assertTrue(self.shop.show_contact_email)

	def test_social_links_parse_into_a_mapping(self):
		self.client.post(reverse('stores_vendor:content'), {
			'social_links': 'instagram=https://ig.example/x, facebook=https://fb.example/y',
		})
		self.shop.refresh_from_db()
		self.assertEqual(self.shop.social_links.get('instagram'), 'https://ig.example/x')
		self.assertEqual(self.shop.social_links.get('facebook'), 'https://fb.example/y')

	def test_malformed_social_links_are_ignored(self):
		self.client.post(reverse('stores_vendor:content'), {
			'social_links': 'garbage-without-equals, instagram=https://ok.example',
		})
		self.shop.refresh_from_db()
		self.assertEqual(list(self.shop.social_links.keys()), ['instagram'])


@override_settings(VENDOR_MODE=True)
class VisibilityWriteTests(VendorWriteTestCase):
	def test_a_vendor_can_opt_into_the_directory_and_catalog(self):
		self.client.post(reverse('stores_vendor:visibility'), {
			'is_listed_in_directory': 'on',
			'is_listed_in_catalog': 'on',
		})
		self.shop.refresh_from_db()
		self.assertTrue(self.shop.is_listed_in_directory)
		self.assertTrue(self.shop.is_listed_in_catalog)

	def test_a_vendor_can_hide_a_single_product_from_the_catalog(self):
		self.client.post(reverse('stores_vendor:visibility'), {
			'is_listed_in_directory': 'on',
			'is_listed_in_catalog': 'on',
			'hidden_product_ids': str(self.product.pk),
		})
		self.product.refresh_from_db()
		self.assertFalse(self.product.is_listed_in_catalog)

		self.client.logout()
		response = self.client.get(reverse('stores_platform:catalog'))
		self.assertNotContains(response, 'Writable Widget')

	def test_a_hidden_product_stays_purchasable_in_its_own_shop(self):
		"""Hiding from the catalog is not withdrawing from sale."""
		self.client.post(reverse('stores_vendor:visibility'), {
			'is_listed_in_directory': 'on',
			'is_listed_in_catalog': 'on',
			'hidden_product_ids': str(self.product.pk),
		})
		self.client.logout()
		response = self.client.get(reverse('stores:shop_home', args=[self.shop.slug]))
		self.assertContains(response, 'Writable Widget')

	def test_a_vendor_cannot_hide_another_shops_product(self):
		self.client.post(reverse('stores_vendor:visibility'), {
			'is_listed_in_catalog': 'on',
			'hidden_product_ids': str(self.rival_product.pk),
		})
		self.rival_product.refresh_from_db()
		self.assertIsNone(self.rival_product.is_listed_in_catalog)

	def test_directory_and_catalog_are_independent(self):
		self.client.post(reverse('stores_vendor:visibility'), {
			'is_listed_in_catalog': 'on',
		})
		self.shop.refresh_from_db()
		self.assertTrue(self.shop.is_listed_in_catalog)
		self.assertFalse(
			self.shop.is_listed_in_directory,
			'turning on the catalog must not silently list the shop',
		)


@override_settings(VENDOR_MODE=True)
class BrandingTests(VendorWriteTestCase):
	def test_a_shop_is_branded_with_its_own_name(self):
		self.client.logout()
		response = self.client.get(reverse('stores:shop_home', args=[self.shop.slug]))
		self.assertContains(response, 'Write Shop')

	def test_the_brand_name_appears_on_a_product_page(self):
		self.shop.tagline = 'Plants and pots'
		self.shop.save()
		self.client.logout()
		response = self.client.get(
			reverse('stores:shop_product_detail', args=[self.shop.slug, self.product.slug])
		)
		self.assertContains(response, 'Write Shop')

	def test_contact_details_are_hidden_until_published(self):
		self.shop.contact_email = 'hidden@example.com'
		self.shop.save()
		self.client.logout()
		response = self.client.get(
			reverse('stores:shop_product_detail', args=[self.shop.slug, self.product.slug])
		)
		self.assertNotContains(response, 'hidden@example.com')

	def test_published_contact_details_are_visible(self):
		self.shop.contact_email = 'shown@example.com'
		self.shop.show_contact_email = True
		self.shop.save()
		self.client.logout()
		response = self.client.get(
			reverse('stores:shop_product_detail', args=[self.shop.slug, self.product.slug])
		)
		self.assertContains(response, 'shown@example.com')

	def test_the_catalog_labels_each_product_with_its_shop(self):
		self.client.logout()
		response = self.client.get(reverse('stores_platform:catalog'))
		self.assertContains(response, 'Write Shop')