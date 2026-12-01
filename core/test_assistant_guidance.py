from django.contrib.auth import get_user_model
from django.db.models import Q
from django.test import TestCase, override_settings
from django.urls import reverse

from core.models import ChatConversation, ChatMessage
from orders.models import Order
from stores.models import Store, StoreMembership, StoreMembershipRole, StoreStatus
from users.models_notification import Notification


@override_settings(VENDOR_MODE=True)
class AssistantGuidanceTests(TestCase):
	def setUp(self):
		user_model = get_user_model()
		self.customer = user_model.objects.create_user(
			username='assistant-customer',
			password='password',
		)
		self.other_customer = user_model.objects.create_user(
			username='assistant-other-customer',
			password='password',
		)
		self.vendor = user_model.objects.create_user(
			username='assistant-vendor',
			password='password',
		)
		self.other_vendor = user_model.objects.create_user(
			username='assistant-other-vendor',
			password='password',
		)
		self.store = Store.objects.create(
			name='Assistant Vendor Shop',
			slug='assistant-vendor-shop',
			owner=self.vendor,
			status=StoreStatus.DRAFT,
		)
		StoreMembership.objects.create(
			user=self.vendor,
			store=self.store,
			role=StoreMembershipRole.OWNER,
		)
		self.other_store = Store.objects.create(
			name='Other Assistant Shop',
			slug='other-assistant-shop',
			owner=self.other_vendor,
			status=StoreStatus.ACTIVE,
		)

	def create_order(self, *, user, store, status='Pending'):
		return Order.objects.create(
			store=store,
			user=user,
			full_name=user.username,
			phone='08000000000',
			delivery_address='Test address',
			total=100,
			status=status,
		)

	def get_guidance(self, user):
		self.client.force_login(user)
		return self.client.get(reverse('core:assistant_guidance')).json()

	def test_anonymous_request_has_no_account_guidance(self):
		response = self.client.get(reverse('core:assistant_guidance'))

		self.assertEqual(response.status_code, 200)
		self.assertFalse(response.json()['authenticated'])
		self.assertEqual(response.json()['tasks'], [])

	def test_signed_in_chat_widget_loads_the_guidance_controller(self):
		self.client.force_login(self.customer)

		response = self.client.get('/')

		self.assertContains(response, 'id="fcAssistantGuidance"')
		self.assertContains(response, 'js/chat-assistant-guidance.js')
		self.assertContains(response, reverse('core:assistant_guidance'))

	def test_vendor_gets_own_application_and_scoped_order_reminders(self):
		self.create_order(user=self.customer, store=self.store)
		self.create_order(user=self.customer, store=self.other_store)

		guidance = self.get_guidance(self.vendor)

		self.assertEqual(guidance['role'], 'vendor')
		titles = [task['title'] for task in guidance['tasks']]
		self.assertIn('Your shop application is still a draft', titles)
		self.assertIn('1 order needs your response', titles)
		self.assertEqual(
			guidance['tour_steps'][0]['url'],
			reverse('stores_vendor:application'),
		)

	def test_vendor_application_page_gets_vendor_guide_before_draft_is_saved(self):
		self.client.force_login(self.customer)

		guidance = self.client.get(
			reverse('core:assistant_guidance'),
			{'page': reverse('stores_vendor:application')},
		).json()

		self.assertEqual(guidance['role'], 'vendor')
		self.assertEqual(
			guidance['tour_steps'][0]['url'],
			reverse('stores_vendor:application'),
		)

	def test_customer_only_sees_their_own_pending_orders_and_unread_updates(self):
		self.create_order(user=self.customer, store=self.store)
		self.create_order(user=self.other_customer, store=self.store)
		Notification.objects.create(
			user=self.customer,
			title='Your order update',
			message='Your order has an update.',
		)
		Notification.objects.create(
			user=self.other_customer,
			title='Private update',
			message='This belongs to another customer.',
		)
		conversation = ChatConversation.objects.create(
			user=self.customer,
			subject='Support',
		)
		ChatMessage.objects.create(
			conversation=conversation,
			sender_type='admin',
			sender_name='Support',
			message='A private support reply.',
		)

		guidance = self.get_guidance(self.customer)
		titles = [task['title'] for task in guidance['tasks']]

		self.assertEqual(guidance['role'], 'customer')
		self.assertIn('You have 1 order awaiting an update', titles)
		expected_unread = Notification.objects.filter(
			Q(user=self.customer) | Q(user__isnull=True),
			is_read=False,
		).count()
		self.assertIn(
			f'{expected_unread} unread notification'
			f'{"s" if expected_unread != 1 else ""}',
			titles,
		)
		self.assertNotIn('Private update', str(guidance))

	def test_unrelated_vendor_orders_are_not_included(self):
		self.create_order(user=self.customer, store=self.other_store)
		self.client.force_login(self.vendor)

		guidance = self.client.get(reverse('core:assistant_guidance')).json()

		self.assertFalse(any('order' in task['title'].lower() for task in guidance['tasks']))

	def test_active_vendor_gets_product_setup_and_vendor_navigation_steps(self):
		Store.objects.filter(pk=self.store.pk).update(status=StoreStatus.ACTIVE)

		guidance = self.get_guidance(self.vendor)

		self.assertIn(
			'Your shop is live but has no products yet',
			[task['title'] for task in guidance['tasks']],
		)
		self.assertEqual(
			guidance['tour_steps'][0]['url'],
			reverse('stores_vendor:home'),
		)

	def test_vendor_also_gets_reminders_for_orders_they_bought(self):
		self.create_order(user=self.vendor, store=self.other_store)

		guidance = self.get_guidance(self.vendor)

		self.assertIn(
			'You have 1 order awaiting an update',
			[task['title'] for task in guidance['tasks']],
		)
