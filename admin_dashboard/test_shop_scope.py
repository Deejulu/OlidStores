"""The admin dashboard's shop filter.

The dashboard is legitimately cross-shop: platform staff exist to see the whole
estate. What it did not have was a way to WORK one shop at a time, and every
bulk action it offered acted on whatever ids arrived in the POST - so a screen
showing one shop's rows could delete or re-status another shop's.

These tests pin the filter to three things, because a filter that only narrows
the list is decoration:

  1. the rows on screen
  2. the ids a bulk action is allowed to touch
  3. the direct links (edit, delete, toggle, order detail) reached from that
     screen
"""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from orders.models import Order
from products.models import Category, Product
from stores.models import Store, StoreStatus


class AdminShopFilterTests(TestCase):

	def setUp(self):
		self.admin = get_user_model().objects.create_superuser(
			username='shopscopeadmin', password='pw', email='admin@example.test',
		)
		self.shop = Store.objects.create(
			name='Scope Shop', slug='scope-shop', owner=self.admin,
			status=StoreStatus.ACTIVE,
		)
		self.rival = Store.objects.create(
			name='Rival Scope Shop', slug='rival-scope-shop', owner=self.admin,
			status=StoreStatus.ACTIVE,
		)
		self.shop_cat = Category.objects.create(store=self.shop, name='Gadgets')
		self.rival_cat = Category.objects.create(store=self.rival, name='Gadgets')

		self.shop_product = Product.objects.create(
			store=self.shop, category=self.shop_cat, name='Scope Widget',
			price=Decimal('10.00'), description='d', stock=5,
		)
		self.rival_product = Product.objects.create(
			store=self.rival, category=self.rival_cat, name='Rival Widget',
			price=Decimal('10.00'), description='d', stock=5,
		)
		self.shop_order = Order.objects.create(
			store=self.shop, full_name='Buyer', phone='0700000001',
			delivery_address='1 Main Street', total=Decimal('10.00'),
		)
		self.rival_order = Order.objects.create(
			store=self.rival, full_name='Other', phone='0700000002',
			delivery_address='2 Other Street', total=Decimal('10.00'),
		)
		self.client.force_login(self.admin)

	# -- the lists ---------------------------------------------------------

	def test_no_filter_shows_every_shop(self):
		response = self.client.get(reverse('admin_dashboard:product_list'))
		self.assertContains(response, 'Scope Widget')
		self.assertContains(response, 'Rival Widget')

	def test_the_product_list_is_narrowed_to_the_chosen_shop(self):
		response = self.client.get(
			reverse('admin_dashboard:product_list'), {'shop': self.shop.slug}
		)
		self.assertContains(response, 'Scope Widget')
		self.assertNotContains(response, 'Rival Widget')
		self.assertEqual(
			[p.name for p in response.context['products']], ['Scope Widget'],
		)

	def test_the_order_list_is_narrowed_to_the_chosen_shop(self):
		response = self.client.get(
			reverse('admin_dashboard:order_list'), {'shop': self.shop.slug}
		)
		self.assertEqual(
			[o.number for o in response.context['orders']], [self.shop_order.number],
		)
		self.assertEqual(response.context['total_count'], 1)

	def test_tab_counts_describe_the_selected_shop(self):
		"""Otherwise the tab headers contradict the rows beneath them."""
		response = self.client.get(
			reverse('admin_dashboard:order_list'), {'shop': self.rival.slug}
		)
		self.assertEqual(response.context['total_count'], 1)
		self.assertEqual(response.context['pending_count'], 1)
		self.assertEqual(response.context['shipped_count'], 0)

	def test_the_pending_orders_screen_is_narrowed_too(self):
		response = self.client.get(
			reverse('admin_dashboard:pending_orders'), {'shop': self.shop.slug}
		)
		self.assertEqual(response.context['total_pending'], 1)
		self.assertEqual(
			[o.number for o in response.context['urgent_orders']]
			+ [o.number for o in response.context['recent_orders']],
			[self.shop_order.number],
		)

	def test_an_unknown_shop_slug_is_a_404_not_a_silent_widening(self):
		response = self.client.get(
			reverse('admin_dashboard:product_list'), {'shop': 'does-not-exist'}
		)
		self.assertEqual(response.status_code, 404)

	# -- bulk actions ------------------------------------------------------

	def test_a_bulk_product_action_stops_at_the_selected_shop(self):
		response = self.client.post(
			reverse('admin_dashboard:product_list'),
			{
				'shop': self.shop.slug,
				'product_ids': [str(self.shop_product.pk), str(self.rival_product.pk)],
				'bulk_action': 'stock_zero',
			},
		)
		self.assertEqual(response.status_code, 302)
		self.assertIn(f'shop={self.shop.slug}', response.url)
		self.shop_product.refresh_from_db()
		self.rival_product.refresh_from_db()
		self.assertEqual(self.shop_product.stock, 0)
		self.assertEqual(
			self.rival_product.stock, 5,
			'a bulk action reached past the shop the admin was looking at',
		)
		self.assertIn('another shop', ' '.join(
			m.message for m in response.wsgi_request._messages
		))

	def test_a_bulk_delete_stops_at_the_selected_shop(self):
		self.client.post(
			reverse('admin_dashboard:product_list'),
			{
				'shop': self.shop.slug,
				'product_ids': [str(self.shop_product.pk), str(self.rival_product.pk)],
				'bulk_action': 'delete',
			},
		)
		self.assertFalse(Product.objects.filter(pk=self.shop_product.pk).exists())
		self.assertTrue(Product.objects.filter(pk=self.rival_product.pk).exists())

	def test_restock_all_zero_stops_at_the_selected_shop(self):
		"""This one ignores the tick boxes entirely and used to ignore the shop too."""
		Product.objects.filter(pk=self.shop_product.pk).update(stock=0)
		Product.objects.filter(pk=self.rival_product.pk).update(stock=0)
		self.client.post(
			reverse('admin_dashboard:product_list'),
			{
				'shop': self.shop.slug,
				'product_ids': [str(self.shop_product.pk)],
				'bulk_action': 'restock_all_zero',
			},
		)
		self.shop_product.refresh_from_db()
		self.rival_product.refresh_from_db()
		self.assertGreater(self.shop_product.stock, 0)
		self.assertEqual(
			self.rival_product.stock, 0,
			'restocking one shop silently restocked every shop',
		)

	def test_a_bulk_order_action_stops_at_the_selected_shop(self):
		self.client.post(
			reverse('admin_dashboard:order_list'),
			{
				'shop': self.shop.slug,
				'order_ids': [str(self.shop_order.pk), str(self.rival_order.pk)],
				'bulk_action': 'mark_shipped',
			},
		)
		self.shop_order.refresh_from_db()
		self.rival_order.refresh_from_db()
		self.assertEqual(self.shop_order.status, 'Shipped')
		self.assertEqual(self.rival_order.status, 'Pending')

	def test_a_bulk_action_with_no_filter_still_reaches_every_shop(self):
		"""An admin who has not chosen a shop is working the platform, on purpose."""
		self.client.post(
			reverse('admin_dashboard:order_list'),
			{
				'order_ids': [str(self.shop_order.pk), str(self.rival_order.pk)],
				'bulk_action': 'mark_shipped',
			},
		)
		self.shop_order.refresh_from_db()
		self.rival_order.refresh_from_db()
		self.assertEqual(self.shop_order.status, 'Shipped')
		self.assertEqual(self.rival_order.status, 'Shipped')

	def test_the_pending_orders_bulk_action_stops_at_the_selected_shop(self):
		self.client.post(
			reverse('admin_dashboard:pending_orders'),
			{
				'shop': self.shop.slug,
				'order_ids': [str(self.shop_order.pk), str(self.rival_order.pk)],
				'action': 'mark_processing',
			},
		)
		self.shop_order.refresh_from_db()
		self.rival_order.refresh_from_db()
		self.assertEqual(self.shop_order.status, 'Processing')
		self.assertEqual(self.rival_order.status, 'Pending')

	def test_a_bulk_action_comes_back_to_the_same_shop(self):
		response = self.client.post(
			reverse('admin_dashboard:order_list'),
			{
				'shop': self.shop.slug,
				'order_ids': [str(self.shop_order.pk)],
				'bulk_action': 'mark_shipped',
			},
		)
		self.assertRedirects(
			response,
			f"{reverse('admin_dashboard:order_list')}?shop={self.shop.slug}",
		)

	# -- direct links from a filtered screen -------------------------------

	def test_a_product_in_another_shop_is_a_404_from_a_filtered_screen(self):
		for route in ('product_edit', 'product_delete', 'product_toggle'):
			with self.subTest(route=route):
				response = self.client.post(
					reverse(f'admin_dashboard:{route}', args=[self.rival_product.pk]),
					{'shop': self.shop.slug},
				)
				self.assertEqual(response.status_code, 404)
		self.rival_product.refresh_from_db()
		self.assertEqual(self.rival_product.stock, 5)
		self.assertTrue(self.rival_product.is_editable)

	def test_the_same_product_is_reachable_without_a_filter(self):
		response = self.client.get(
			reverse('admin_dashboard:product_edit', args=[self.rival_product.pk])
		)
		self.assertEqual(response.status_code, 200)

	def test_an_order_in_another_shop_is_a_404_from_a_filtered_screen(self):
		response = self.client.get(
			reverse('admin_dashboard:order_detail', args=[self.rival_order.pk]),
			{'shop': self.shop.slug},
		)
		self.assertEqual(response.status_code, 404)

	# -- the nav ------------------------------------------------------------

	def test_the_admin_nav_is_gated_on_the_same_flag_as_the_decorator(self):
		"""A superuser whose role is not 'admin' keeps the link; a role='admin'
		non-superuser loses it, because following it would bounce them home."""
		response = self.client.get(reverse('admin_dashboard:dashboard_home'))
		body = response.content.decode()
		self.assertIn('/admin-dashboard/', body)

		self.admin.role = 'customer'
		self.admin.save(update_fields=['role'])
		response = self.client.get(reverse('admin_dashboard:dashboard_home'))
		self.assertIn('/admin-dashboard/', response.content.decode())

	def test_no_template_syntax_reaches_the_admin_pages(self):
		"""Multi-line {# #} is not a comment in Django; it renders as text.

		The nav and the shop-filter explanations were both written that way and
		both were visible on the page until this check existed.
		"""
		for route in (
			'admin_dashboard:dashboard_home',
			'admin_dashboard:product_list',
			'admin_dashboard:order_list',
			'admin_dashboard:pending_orders',
		):
			with self.subTest(page=route):
				body = self.client.get(reverse(route)).content.decode('utf-8', 'replace')
				for marker in ('{#', '#}', '{%', '%}'):
					self.assertNotIn(
						marker, body,
						f'template syntax {marker!r} was rendered as text on {route}',
					)

	def test_no_template_syntax_reaches_a_shop_filtered_screen(self):
		body = self.client.get(
			reverse('admin_dashboard:product_list'), {'shop': self.shop.slug},
		).content.decode('utf-8', 'replace')
		for marker in ('{#', '#}', '{%', '%}'):
			self.assertNotIn(marker, body)
