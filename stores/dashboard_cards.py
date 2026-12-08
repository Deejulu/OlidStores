"""The card grid shared by the admin's Personal Shop page and the vendor panel.

Both dashboards are the same screen for two audiences, and the only real
difference between them is where a card points. That difference used to be
expressed by keeping two near-identical templates in step by hand, which is
how they drifted: a button could say "View Analytics" while pointing at the
activity log, and one side silently gained a wording change the other never got.

So the cards are DATA. This module is the single place that decides what a card
is called and where it goes for each role, and both pages render the one
partial in ``templates/shops/_dashboard_cards.html``.

A card that has no honest destination for a role is still rendered, but inert.
Dropping it would make the two grids different lengths, which is the exact
thing that reads as "these are two different pages".
"""

from django.urls import NoReverseMatch, reverse

# key, icon, icon_class, title, description, button label, button icon
CARD_SPECS = (
	('products', 'fa-box', 'icon-primary', 'Products',
	 'Manage all products, prices, and images', 'Manage Products', 'fa-cog'),
	('categories', 'fa-list', 'icon-success', 'Categories',
	 'Create and edit product categories', 'Manage Categories', 'fa-tags'),
	('orders', 'fa-shopping-cart', 'icon-warning', 'Orders',
	 'View and manage customer orders', 'Manage Orders', 'fa-clipboard-list'),
	('payments', 'fa-credit-card', 'icon-success', 'Payments',
	 'Monitor Paystack transactions and payment status', 'View Payments', 'fa-chart-bar'),
	('customers', 'fa-users', 'icon-info', 'Customers',
	 'View and manage customer accounts', 'View Customers', 'fa-user-friends'),
	('analytics', 'fa-chart-line', 'icon-primary', 'Analytics',
	 'View sales, user, and product analytics', 'View Analytics', 'fa-chart-pie'),
	('chat', 'fa-envelope', 'icon-warning', 'Chat Inbox',
	 'View and respond to customer chat conversations', 'Open Chat Inbox', 'fa-comments'),
	('feedback', 'fa-comments', 'icon-info', 'Feedback',
	 'View and manage customer feedback messages', 'View Feedback', 'fa-comment-dots'),
	('shop_details', 'fa-address-card', 'icon-dark', 'Shop details',
	 'Your shop name and how customers reach you', 'Edit shop details', 'fa-pen'),
	('content_management', 'fa-sliders', 'icon-primary', 'Content management',
	 'Your shop colour, and where and how much you deliver',
	 'Open content management', 'fa-sliders'),
	('payout', 'fa-building-columns', 'icon-primary', 'Vendor Approval',
	 'Your submitted details and approval status', 'View vendor approval', 'fa-check-circle'),
	('lookbook', 'fa-images', 'icon-warning', 'Lookbook',
 	 'The public gallery page', 'Open Lookbook', 'fa-image'),
 	('about', 'fa-circle-info', 'icon-success', 'About & contact',
 	 'The public pages customers read before buying', 'Open About', 'fa-circle-info'),
 )

# Cards that only make sense once the account actually owns a shop.
SHOP_SCOPED = frozenset({'shop_details', 'payout'})


def _safe(reverse_kwargs, namespace_name, **kwargs):
	"""reverse() that returns None instead of exploding on a missing route.

	Used for the literal /gallery/ and /about/ destinations, which are plain
	URLs in the templates rather than named routes. If one is renamed out from
	under us the card degrades instead of taking the whole dashboard down.
	"""
	try:
		return reverse(namespace_name, kwargs=kwargs or None)
	except NoReverseMatch:
		return None


def build_cards(role, store=None):
	"""The card grid for one dashboard.

	``role`` is 'admin' for the super admin running their own shop, or 'vendor'
	for anybody else with a shop. ``store`` is the shop being managed, needed
	for the cards that point at a store's own public pages.
	"""
	assert role in ('admin', 'vendor'), role

	cards = []

	for (key, icon, icon_class, title, description,
		 button_label, button_icon) in CARD_SPECS:

		card = {
			'key': key,
			'icon': icon,
			'icon_class': icon_class,
			'title': title,
			'description': description,
			'button_label': button_label,
			'button_icon': button_icon,
			'url': None,
			'note': '',
		}

		# A card about "your shop" is meaningless when the account has no shop.
		if key in SHOP_SCOPED and store is None:
			continue

		if role == 'admin':
			_admin_urls(card, key, store)
		else:
			_vendor_urls(card, key, store)

		cards.append(card)

	return cards


def _admin_urls(card, key, store):
	"""Where each card goes for the super admin running their own shop.

	When the admin is on their Personal Shop page, list views that honour
	the ``?shop=<slug>`` query parameter (product_list, order_list, etc.)
	are pointed at with that filter attached, so the Products tab shows
	only this admin's own shop products instead of every shop's.
	"""
	admin = 'admin_dashboard:'
	vendor = 'stores_vendor:'

	def _scope(url):
		"""Append ?shop=<slug> to a list view when a store is in play."""
		if store is None or not url:
			return url
		sep = '&' if '?' in url else '?'
		return f'{url}{sep}shop={store.slug}'

	if key == 'products':
		card['url'] = _scope(reverse(admin + 'product_list'))
	elif key == 'categories':
		card['url'] = reverse(admin + 'category_list')
	elif key == 'orders':
		card['url'] = _scope(reverse(admin + 'order_list'))
	elif key == 'payments':
		# Payments, Customers and Chat now honour ?shop=<slug>, so the
		# admin's Personal Shop page shows their own shop's figures instead
		# of platform totals - matching Products and Orders.
		card['url'] = _scope(reverse(admin + 'payments_dashboard'))
	elif key == 'customers':
		card['url'] = _scope(reverse(admin + 'customer_list'))
	elif key == 'analytics':
		# Admin's own shop: point at the shop-scoped analytics route so the
		# figures are pinned to this shop, not platform totals. The ?shop=
		# query param won't scope analytics — it reads store_slug from URL.
		if store is not None:
			card['url'] = reverse(admin + 'analytics_store', args=[store.slug])
		else:
			card['url'] = reverse(admin + 'analytics_dashboard')
	elif key == 'chat':
		card['url'] = _scope(reverse(admin + 'chat_list'))
	elif key == 'feedback':
		card['url'] = reverse(admin + 'feedback_list')
	elif key == 'shop_details':
		card['url'] = reverse(vendor + 'content')
	elif key == 'payout':
		card['url'] = reverse(vendor + 'payout')
	elif key == 'lookbook':
		card['url'] = '/gallery/'
	elif key == 'about':
		card['url'] = '/about/'


def _vendor_urls(card, key, store):
	"""Where each card goes for a vendor.

	Two cards have no vendor equivalent in this build and are rendered inert
	rather than aimed at something unrelated. A button labelled "View
	Analytics" that opens the activity log is worse than one that admits it has
	nowhere to go: the first is a lie the vendor only discovers by clicking.
	"""
	vendor = 'stores_vendor:'

	if key == 'products':
		card['url'] = reverse(vendor + 'products')
	elif key == 'categories':
		card['url'] = reverse(vendor + 'categories')
	elif key == 'orders':
		card['url'] = reverse(vendor + 'orders')
	elif key == 'payments':
		card['url'] = reverse(vendor + 'payments')
	elif key == 'customers':
		card['url'] = reverse(vendor + 'customers')
	elif key == 'analytics':
		# A real analytics page now exists for a vendor: stores_vendor:analytics
		# renders the admin's own analytics view pinned to their shop. Before
		# that this card had nowhere honest to go and was aimed at the activity
		# log, which is why the button had to be renamed away from "Analytics".
		card['url'] = reverse(vendor + 'analytics')
	elif key == 'chat':
		# The admin's own chat inbox template, with this shop's threads. The
		# platform conversation is pinned first by the view, because that is
		# the thread a vendor has to answer - see vendor_conversations.
		card['url'] = reverse(vendor + 'messages')
	elif key == 'feedback':
		card['url'] = None
		card['note'] = 'No feedback inbox in the vendor panel yet.'
	elif key == 'shop_details':
		card['url'] = reverse(vendor + 'content')
	elif key == 'content_management':
		# The vendor's own content management hub. Shop colour and their
		# delivery settings both live there; the curated city and town lists
		# deliberately do not, because those are platform-wide and one
		# vendor editing them would reprice everybody else's customers. The
		# admin is the only one who edits those, on their own review page.
		card['url'] = reverse(vendor + 'content_management')
	elif key == 'payout':
		card['url'] = reverse(vendor + 'payout')
	elif key == 'lookbook' and store is not None:
		card['url'] = reverse('stores:shop_lookbook', args=[store.slug])
	elif key == 'about' and store is not None:
		card['url'] = reverse('stores:shop_contact', args=[store.slug])