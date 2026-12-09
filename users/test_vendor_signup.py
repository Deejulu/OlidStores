"""Signing up to buy, or to sell.

David's requirement: a person chooses at signup whether they are here to buy or
to sell. A seller gives the contact details a shop needs, and those details are
immediately visible to the admin and - once the shop is public - on the vendor's
own shop page so customers can reach them.

The choice does NOT set the user's `role`. Vendor authority comes from
StoreMembership alone, so someone can sell on one shop and buy from another.
These tests pin that down, because conflating the two is how a customer
silently loses the ability to shop.
"""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from products.models import Category, Product
from stores.models import Store, StoreMembership, StoreMembershipRole, StoreStatus
from stores.utils import DEFAULT_STORE_SLUG
from delivery.models import StoreDeliverySettings
from users.forms import SignupForm

LIT = override_settings(VENDOR_MODE=True)


class SignupAccountTypeTests(TestCase):
	def setUp(self):
		self.User = get_user_model()
		from users.models import SecurityQuestion
		self.qids = [q.id for q in SecurityQuestion.objects.all()[:3]]
		# The form requires three DISTINCT questions.
		index = 0
		while len(self.qids) < 3:
			extra = SecurityQuestion.objects.create(
				question_key=f'extra_q{index}',
				question_text=f'Extra question {index}',
			)
			self.qids.append(extra.id)
			index += 1

	def _payload(self, **overrides):
		data = {
			'first_name': 'Ada',
			'last_name': 'Obi',
			'password1': 'correct-horse-1',
			'password2': 'correct-horse-1',
			'security_question_1': self.qids[0],
			'security_answer_1': 'london',
			'security_question_2': self.qids[1],
			'security_answer_2': 'nairobi',
			'security_question_3': self.qids[2],
			'security_answer_3': 'kumasi',
			'account_type': SignupForm.ACCOUNT_CUSTOMER,
		}
		data.update(overrides)
		return data

	def _signup(self, **overrides):
		return self.client.post(reverse('users:signup'), self._payload(**overrides))

	def _vendor_signup(self, shop='Green Acres', **extra):
		# phone is unique on CustomUser, so each signup in a test needs its own.
		self._signup_count = getattr(self, '_signup_count', 0) + 1
		data = {
			'vendor_shop_name': shop,
			'vendor_email': f'hello+{self._signup_count}@greenacres.example',
			'vendor_phone': f'+23480123456{self._signup_count:02d}',
			'vendor_social': 'https://instagram.com/greenacres',
			'base_state': 'Abia',
			'base_lga': 'Aba North',
			'base_price': '500',
			'bank_name': 'Test Bank',
			'bank_code': '044',
			'account_number': '0123456789',
			'account_holder_name': 'Ada Obi',
		}
		data.update(extra)
		return self._signup(account_type=SignupForm.ACCOUNT_VENDOR, **data)

	def _shops_created_by_signup(self):
		"""Shops this signup created.

		Rendering any page can create the platform's default store, because the
		category context processor calls get_default_store(). Counting every
		store therefore measures the wrong thing - only shops that belong to a
		signed-up person are relevant here.
		"""
		return Store.objects.exclude(slug=DEFAULT_STORE_SLUG)

	def test_a_customer_signup_creates_no_shop(self):
		self._signup()
		self.assertEqual(self._shops_created_by_signup().count(), 0)
		self.assertEqual(StoreMembership.objects.count(), 0)

	def test_a_vendor_signup_creates_a_draft_shop_with_their_details(self):
		self._vendor_signup()
		store = Store.objects.get()
		self.assertEqual(store.name, 'Green Acres')
		self.assertEqual(store.status, StoreStatus.DRAFT)
		self.assertTrue(store.contact_email.endswith('@greenacres.example'))
		self.assertTrue(store.contact_phone.startswith('+23480123456'))
		self.assertEqual(
			store.social_links.get('instagram'), 'https://instagram.com/greenacres',
		)
		self.assertEqual(store.bank_name, 'Test Bank')
		self.assertEqual(store.bank_code, '044')
		self.assertEqual(store.account_number, '0123456789')
		self.assertEqual(store.account_holder_name, 'Ada Obi')
		delivery_settings = StoreDeliverySettings.objects.get(store=store)
		self.assertEqual(delivery_settings.base_state, 'Abia')
		self.assertEqual(delivery_settings.base_lga, 'Aba North')
		self.assertEqual(delivery_settings.base_price, Decimal('500'))

	def test_a_vendor_signup_saves_the_selected_base_town(self):
		"""The town dropdown is populated by JS, so the server must accept
		the same reviewed towns as choices on POST. Resetting the choices
		to the placeholder alone refused every vendor who picked a town."""
		from delivery.models import DeliveryLocation, DeliveryZone, MajorCity, Town
		aba_north = DeliveryLocation.objects.filter(state='Abia', lga='Aba North').first()
		if aba_north is None:
			zone = DeliveryZone.objects.order_by('pk').first() or DeliveryZone.objects.create(name='Test zone')
			aba_north = DeliveryLocation.objects.create(state='Abia', lga='Aba North', zone=zone)
		aba, _ = MajorCity.objects.update_or_create(
			state='Abia', city='Aba', defaults={'is_reviewed': True},
		)
		Town.objects.update_or_create(
			city=aba, name='Ariaria',
			defaults={'lga': aba_north, 'is_reviewed': True},
		)
		response = self._vendor_signup(base_city='Ariaria')
		self.assertEqual(response.status_code, 302)
		delivery_settings = StoreDeliverySettings.objects.get(store=Store.objects.get())
		self.assertEqual(delivery_settings.base_city, 'Ariaria')

	def test_a_vendors_contact_details_land_on_their_user_record(self):
		self._vendor_signup()
		owner = Store.objects.get().owner
		self.assertTrue(owner.email.endswith('@greenacres.example'))
		self.assertTrue(owner.phone.startswith('+23480123456'))

	def test_a_vendors_role_is_still_customer(self):
		"""Vendor authority is membership, never the role field."""
		self._vendor_signup()
		self.assertEqual(Store.objects.get().owner.role, 'customer')

	def test_a_vendor_gets_an_owner_membership(self):
		self._vendor_signup()
		membership = StoreMembership.objects.get()
		self.assertEqual(membership.role, StoreMembershipRole.OWNER)
		self.assertEqual(membership.user_id, Store.objects.get().owner_id)

	def test_a_vendor_signup_without_contact_details_is_refused(self):
		response = self._vendor_signup(vendor_email='', vendor_phone='')
		self.assertEqual(response.status_code, 200)
		self.assertEqual(self._shops_created_by_signup().count(), 0)
		self.assertContains(response, 'business email')

	def test_a_customer_does_not_need_the_vendor_fields(self):
		response = self._signup()
		self.assertEqual(response.status_code, 302)
		self.assertEqual(self._shops_created_by_signup().count(), 0)

	@override_settings(VENDOR_MODE=True)
	def test_the_shop_is_not_public_before_approval(self):
		self._vendor_signup()
		store = Store.objects.get()
		self.assertNotEqual(store.status, StoreStatus.ACTIVE)
		with LIT:
			response = self.client.get(
				reverse('stores:shop_home', args=[store.slug])
			)
		self.assertEqual(response.status_code, 404)
		self.assertNotContains(
			self.client.get(reverse('stores_platform:directory')), store.name,
		)

	@override_settings(VENDOR_MODE=True)
	def test_a_vendors_details_are_visible_to_the_admin(self):
		self._vendor_signup()
		admin = self.User.objects.create_superuser(
			username='signupadmin', password='pw', email='admin@example.com',
		)
		self.client.force_login(admin)
		response = self.client.get(reverse('stores_admin:admin_business_owners'))
		self.assertContains(response, 'Green Acres')

	def test_two_vendors_get_separate_shops_and_no_cross_membership(self):
		self._vendor_signup(shop='Acme Flowers', vendor_email='acme@example.com')
		self.client.logout()
		self._vendor_signup(shop='Beta Plants', vendor_email='beta@example.com')

		self.assertEqual(Store.objects.count(), 2)
		self.assertEqual(StoreMembership.objects.count(), 2)
		for membership in StoreMembership.objects.select_related('store'):
			self.assertFalse(
				membership.user.store_memberships
				.filter(store__in=Store.objects.exclude(pk=membership.store_id))
				.exists(),
				'a vendor ended up with access to another vendor shop',
			)


class VendorContactVisibilityTests(TestCase):
	"""Once a shop is live, customers can reach the vendor."""

	def setUp(self):
		User = get_user_model()
		self.owner = User.objects.create_user(username='shownowner', password='pw')
		self.store = Store.objects.create(
			name='Visible Shop', slug='visible-shop', owner=self.owner,
			status=StoreStatus.ACTIVE, tagline='We are here',
			contact_email='shop@example.com', contact_phone='+2348011111111',
			social_links={'instagram': 'https://instagram.com/visibleshop'},
			show_contact_email=True, show_contact_phone=True, show_social_links=True,
		)
		StoreMembership.objects.create(
			user=self.owner, store=self.store, role=StoreMembershipRole.OWNER,
		)
		self.category = Category.objects.create(store=self.store, name='Shop Items')
		self.product = Product.objects.create(
			store=self.store, name='Visible Widget', price=Decimal('500.00'),
			description='d', category=self.category, stock=5, size='medium',
		)

	def test_contact_details_show_on_the_product_page_when_published(self):
		with LIT:
			response = self.client.get(
				reverse('stores:shop_product_detail', args=[self.store.slug, self.product.slug])
			)
		self.assertContains(response, 'shop@example.com')
		self.assertContains(response, '+2348011111111')
		self.assertContains(response, 'https://instagram.com/visibleshop')

	def test_contact_details_stay_hidden_until_published(self):
		self.store.show_contact_email = False
		self.store.show_contact_phone = False
		self.store.show_social_links = False
		self.store.save()
		with LIT:
			response = self.client.get(
				reverse('stores:shop_product_detail', args=[self.store.slug, self.product.slug])
			)
		self.assertNotContains(response, 'shop@example.com')
		self.assertNotContains(response, '+2348011111111')

	@override_settings(VENDOR_MODE=True)
	def test_the_admin_can_always_reach_the_shop_record(self):
		admin = get_user_model().objects.create_superuser(
			username='contactadmin', password='pw', email='ca@example.com',
		)
		self.client.force_login(admin)
		response = self.client.get(
			reverse('stores_admin:admin_store', args=[self.store.slug])
		)
		self.assertEqual(response.status_code, 200)
		self.assertEqual(self.store.contact_email, 'shop@example.com')