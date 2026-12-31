"""Order placement shared by every checkout payment path.

The checkout view used to duplicate stock reservation, order creation, item
creation, activity tracking and cart cleanup once per payment method. Keeping
that logic here means the multi-vendor split in Phase 2 is written once.
"""

from decimal import Decimal

from django.core.cache import cache
from django.db import transaction

from products.models import Product, ProductVariant
from stores.ledger import current_commission_rate
from stores.utils import get_default_store

from .models import CartItem, Order, OrderAuditLog, OrderItem, OrderNumberSequence, PaymentTransaction


class InsufficientStockError(Exception):
	"""Raised when a cart line cannot be reserved at order time."""

	def __init__(self, message):
		super().__init__(message)
		self.message = message


class StoreNotPurchasable(Exception):
	"""Raised when the shop a cart belongs to is not open for orders."""

	def __init__(self, message):
		super().__init__(message)
		self.message = message


class ProductUnavailable(Exception):
	"""Raised when something in the basket is no longer on sale."""

	def __init__(self, message):
		super().__init__(message)
		self.message = message


def _unavailable_names(items):
	"""Names in a basket that can no longer be bought, in cart order."""
	from products.models import Product

	names = []
	product_ids = {item.product_id for item in items}
	if not product_ids:
		return names
	for product in Product.objects.filter(id__in=product_ids).only('name', 'is_editable'):  # scoping:ignore ids come from the caller's already store-bound cart
		if not product.is_editable:
			names.append(product.name)
	return names


def _store_is_purchasable(store):
	"""Whether a shop may currently take orders.

	The default store is exempt: it is the platform's own shop and predates the
	activation gate, so applying it there would take the live site offline.
	"""
	if store is None:
		return False
	from stores.utils import DEFAULT_STORE_SLUG
	if store.slug == DEFAULT_STORE_SLUG:
		return True
	from stores.models import StoreStatus
	return store.status == StoreStatus.ACTIVE


def place_order_group(
	*,
	items,
	payment_method,
	status,
	store=None,
	user=None,
	full_name='',
	phone='',
	email='',
	delivery_address='',
	delivery_fee=Decimal('0.00'),
	delivery_option='2d',
	delivery_band=None,
	delivery_state='',
	delivery_lga='',
	delivery_city='',
	delivery_town='',
	delivery_lga_source='',
	notes='',
	reserve_stock=True,
	payment_reference='',
	payment_amount=None,
	payment_currency='NGN',
	payment_channel='',
	payment_raw=None,
	split_code='',
	cart=None,
	unit_prices=None,
	order_group=None,
	vendor_groups=None,
):
	"""Create the order(s), their items and their payment record in one transaction.

	Stock is reserved under a row lock and an audit marker is written in the
	same transaction. The marker is what the status-change signal checks, so
	shipping a paid order never decrements the same units twice.

	Pass `unit_prices` when the caller already priced the cart through
	`authoritative_prices` — for example to verify a payment against the same
	figures the order then records. Left out, the prices are computed here.

	For multi-vendor checkouts, pass `vendor_groups` as a dict keyed by store,
	each value containing:
	{
		'items': [cart_items_for_this_store],
		'delivery_fee': Decimal,
		'delivery_band': band_object,
		'delivery_state': str,
		'delivery_lga': str,
		'delivery_city': str,
	}

	When `vendor_groups` is provided, the function creates one `Order` per
	vendor, all linked to the same `OrderGroup`, plus one `PaymentTransaction`
	linked to that group. The legacy single-order path is preserved when
	`vendor_groups` is not provided.
	"""
	if vendor_groups:
		return _place_multi_vendor_order_group(
			vendor_groups=vendor_groups,
			payment_method=payment_method,
			status=status,
			user=user,
			full_name=full_name,
			phone=phone,
			email=email,
			delivery_address=delivery_address,
			delivery_option=delivery_option,
			notes=notes,
			reserve_stock=reserve_stock,
			payment_reference=payment_reference,
			payment_amount=payment_amount,
			payment_currency=payment_currency,
			payment_channel=payment_channel,
			payment_raw=payment_raw,
			split_code=split_code,
			cart=cart,
			items=items,
			unit_prices=unit_prices,
			order_group=order_group,
		)

	order_store = store or get_default_store()

	# Re-checked here, inside the service, rather than in the view: a suspended
	# or unapproved shop's items must not be purchasable through ANY path, and
	# the view is only one of them.
	if not _store_is_purchasable(order_store):
		raise StoreNotPurchasable(
			f'{order_store.name} is not currently open for orders.'
		)

	# A product the operator has paused must not be sold by finishing a checkout
	# that was started before it was paused. The storefront and catalog filter
	# it too; this is the last gate, and it runs here so no path skips it.
	paused = _unavailable_names(items)
	if paused:
		raise ProductUnavailable(
			'No longer available: ' + ', '.join(paused)
			+ '. Remove it from your basket to continue.'
		)

	# Allocate the order number OUTSIDE the transaction so a collision cannot
	# leave the transaction in a rollback-only state (which previously caused
	# the retry to reuse the same number and 500).
	order_number = OrderNumberSequence.allocate()

	with transaction.atomic():
		unit_prices = (
			authoritative_prices(items) if unit_prices is None else unit_prices
		)

		if reserve_stock:
			for item in _lock_order(items):
				_reserve_stock(item)

		order = Order.objects.create(
			number=order_number,
			store=order_store,
			user=user if (user and user.is_authenticated) else None,
			full_name=full_name,
			phone=phone,
			email=email,
			delivery_address=delivery_address,
			# From the same authoritative prices the caller verified against, so the
			# recorded goods value and the charged amount cannot disagree.
			total=authoritative_total(items, unit_prices),
			delivery_fee=delivery_fee,
			delivery_option=delivery_option,
			delivery_band=delivery_band,
			delivery_state=delivery_state,
			delivery_lga=delivery_lga,
			delivery_city=delivery_city,
			delivery_town=delivery_town,
			delivery_lga_source=delivery_lga_source,
			status=status,
			notes=notes,
			payment_method=payment_method,
			order_group=order_group,
			# The commission rate in force at the moment of sale, recorded on the
			# order itself. The ledger and the refund path both read this rather
			# than the live setting, so changing the rate later cannot rewrite
			# what a past sale earned - or reverse a refund on a ratio that was
			# never charged. Read INSIDE the transaction so an order can never be
			# recorded against a rate that changed while it was being written.
			commission_rate_snapshot=current_commission_rate(),
		)

		OrderItem.objects.bulk_create([
			OrderItem(
				order=order,
				product=item.product,
				variant=item.variant,
				quantity=item.quantity,
				price=unit,
			)
			for unit, item in zip(unit_prices, items)
		])

		if reserve_stock:
			OrderAuditLog.objects.create(
				order=order,
				action='stock_reduction',
				changes={
					'reduced': True,
					'payment_method': payment_method,
					'triggering_status': status,
					'previous_status': None,
				},
			)

		if payment_reference:
			PaymentTransaction.objects.create(
				reference=payment_reference,
				order=order,
				order_group=order_group,
				store=order.store,
				split_code=split_code or '',
				amount=payment_amount,
				currency=payment_currency,
				status=status,
				payment_method=payment_channel,
				raw_response=payment_raw,
			)

		if cart is not None:
			# Clear only the lines this order actually placed. Wiping the whole
			# cart would delete items the customer never ordered if the basket
			# changed after the caller materialised `items` — which the
			# cross-shop switch flow makes a real possibility.
			placed_line_ids = [item.pk for item in items if item.pk]
			if placed_line_ids:
				# Delete by primary key, which the caller's already-scoped cart
				# supplied. A store filter here would silently skip clearing if
				# the cart's store and the item's store ever disagreed.
				CartItem.objects.filter(pk__in=placed_line_ids).delete()  # scoping:ignore deleting by pk from the caller's scoped cart

		_track_activity(user, order)

	cache.delete('order_tab_counts')
	return order


def _place_multi_vendor_order_group(
	*,
	vendor_groups,
	payment_method,
	status,
	user=None,
	full_name='',
	phone='',
	email='',
	delivery_address='',
	delivery_option='2d',
	notes='',
	reserve_stock=True,
	payment_reference='',
	payment_amount=None,
	payment_currency='NGN',
	payment_channel='',
	payment_raw=None,
	split_code='',
	cart=None,
	items=None,
	unit_prices=None,
	order_group=None,
):
	"""Create one order per vendor, all linked to the same OrderGroup.

	Every order is created inside one atomic transaction, so either every
	vendor gets their order or none do. Stock is reserved in the same
	transaction.
	"""
	from .models import OrderGroup

	if not vendor_groups:
		raise ValueError('vendor_groups must not be empty')

	# Re-check every vendor's active status immediately before payment.
	# A vendor can be suspended between cart-add and checkout.
	from stores.models import StoreStatus
	for store in vendor_groups:
		if store.status != StoreStatus.ACTIVE:
			from stores.utils import get_default_store
			if store.slug != get_default_store().slug:
				raise StoreNotPurchasable(
					f'{store.name} is no longer accepting orders.'
				)

	# Re-check every item for paused/unavailable products across all vendors.
	all_vendor_items = [item for gd in vendor_groups.values() for item in gd['items']]
	paused = _unavailable_names(all_vendor_items)
	if paused:
		raise ProductUnavailable(
			'No longer available: ' + ', '.join(paused)
			+ '. Remove it from your basket to continue.'
		)

	# Map flat cart-level unit_prices to each line item so every store receives
	# only the prices for its own items instead of the whole cart's list.
	price_by_obj_id = {}
	price_by_pk = {}
	if unit_prices is not None and items is not None and len(items) == len(unit_prices):
		for cart_item, price in zip(items, unit_prices):
			price_by_obj_id[id(cart_item)] = price
			if cart_item.pk:
				price_by_pk[cart_item.pk] = price

	# Pre-allocate one order number per vendor OUTSIDE the transaction, so a
	# collision cannot leave the transaction rollback-only.
	order_numbers = {store: OrderNumberSequence.allocate() for store in vendor_groups}

	with transaction.atomic():
		group = order_group or OrderGroup.objects.create(
			user=user if (user and user.is_authenticated) else None,
			status=status,
		)

		created_orders = []
		all_placed_line_ids = []
		total_goods = Decimal('0.00')
		total_delivery = Decimal('0.00')

		for store, group_data in vendor_groups.items():
			store_items = group_data['items']
			store_delivery_fee = group_data.get('delivery_fee', Decimal('0.00'))
			store_delivery_band = group_data.get('delivery_band')
			store_delivery_state = group_data.get('delivery_state', '')
			store_delivery_lga = group_data.get('delivery_lga', '')
			store_delivery_city = group_data.get('delivery_city', '')
			store_delivery_town = group_data.get('delivery_town', '')
			store_delivery_lga_source = group_data.get('delivery_lga_source', '')

			if unit_prices is not None and len(store_items) > 0:
				mapped = []
				can_map = True
				for item in store_items:
					if id(item) in price_by_obj_id:
						mapped.append(price_by_obj_id[id(item)])
					elif item.pk and item.pk in price_by_pk:
						mapped.append(price_by_pk[item.pk])
					else:
						can_map = False
						break
				store_unit_prices = mapped if can_map else authoritative_prices(store_items)
			else:
				store_unit_prices = authoritative_prices(store_items)
			store_goods_total = authoritative_total(store_items, store_unit_prices)
			total_goods += store_goods_total
			total_delivery += store_delivery_fee

			if reserve_stock:
				for item in _lock_order(store_items):
					_reserve_stock(item)

			order = Order.objects.create(
				number=order_numbers[store],
				store=store,
				order_group=group,
				user=user if (user and user.is_authenticated) else None,
				full_name=full_name,
				phone=phone,
				email=email,
				delivery_address=delivery_address,
				total=store_goods_total,
				delivery_fee=store_delivery_fee,
				delivery_option=delivery_option,
				delivery_band=store_delivery_band,
				delivery_state=store_delivery_state,
				delivery_lga=store_delivery_lga,
				delivery_city=store_delivery_city,
				delivery_town=store_delivery_town,
				delivery_lga_source=store_delivery_lga_source,
				status=status,
				notes=notes,
				payment_method=payment_method,
				commission_rate_snapshot=current_commission_rate(),
			)

			OrderItem.objects.bulk_create([
				OrderItem(
					order=order,
					product=item.product,
					variant=item.variant,
					quantity=item.quantity,
					price=unit,
				)
				for unit, item in zip(store_unit_prices, store_items)
			])

			if reserve_stock:
				OrderAuditLog.objects.create(
					order=order,
					action='stock_reduction',
					changes={
						'reduced': True,
						'payment_method': payment_method,
						'triggering_status': status,
						'previous_status': None,
					},
				)

			placed_line_ids = [item.pk for item in store_items if item.pk]
			all_placed_line_ids.extend(placed_line_ids)
			created_orders.append(order)
			_track_activity(user, order)

		if payment_reference:
			PaymentTransaction.objects.create(
				reference=payment_reference,
				order_group=group,
				store=None,
				split_code=split_code or '',
				amount=payment_amount or Decimal('0.00'),
				currency=payment_currency,
				status=status,
				payment_method=payment_channel,
				raw_response=payment_raw,
			)

		if cart is not None and all_placed_line_ids:
			CartItem.objects.filter(pk__in=all_placed_line_ids).delete()  # scoping:ignore deleting by pk from the caller's scoped cart

		cache.delete('order_tab_counts')
		return group, created_orders


def _lock_order(items):
	"""The order rows must be locked in a stable order.

	Every concurrent checkout touching two of the same shops would otherwise
	lock them in whatever order its cart happened to be in, and two carts listing
	the same two products in opposite order deadlock. Sorting by the primary key
	of whatever is being locked makes every transaction agree on the order.
	"""
	return sorted(
		items,
		key=lambda item: (
			item.variant_id if item.variant_id else 0,
			item.product_id,
		),
	)


def _reserve_stock(item):
	"""Lock and decrement stock for one cart line."""
	if item.variant:
		variant = ProductVariant.objects.select_for_update().get(pk=item.variant.pk)
		if variant.stock < item.quantity:
			raise InsufficientStockError(f'Insufficient stock for {variant.name}.')
		variant.stock -= item.quantity
		variant.save(update_fields=['stock'])
		return

	product = Product.objects.select_for_update().get(pk=item.product.pk)
	if product.stock < item.quantity:
		raise InsufficientStockError(f'Insufficient stock for {product.name}.')
	product.stock -= item.quantity
	product.save(update_fields=['stock'])


def authoritative_prices(items):
	"""The current unit price of every cart line, re-read from the catalogue.

	THE PRICE CONTRACT. `CartItem.price` is a snapshot taken when the item was
	added, so it goes stale the moment a vendor changes a price. The amount a
	customer is verified against and the amount recorded on the order must be the
	same number, so both come from here and never from the snapshot.

	Returns a list positionally aligned with `items`.
	"""
	return [_line_price(item) for item in items]


def authoritative_total(items, unit_prices=None):
	"""The goods value of a cart at CURRENT prices.

	Delivery is excluded deliberately: it depends on the destination, is
	computed by the delivery app, and belongs to the platform.
	"""
	unit_prices = authoritative_prices(items) if unit_prices is None else unit_prices
	return sum(
		(unit * item.quantity for unit, item in zip(unit_prices, items)),
		Decimal('0.00'),
	).quantize(Decimal('0.01'))


def _line_price(item):
	"""The current price of a cart line, read from the product row.

	CartItem.price is a snapshot taken when the item was added to the cart, so
	a vendor raising a price mid-session would otherwise silently charge the
	old one and the recorded order total would disagree with the amount the
	Paystack verification expects.
	"""
	price = item.product.price
	if item.variant:
		price = price + (item.variant.additional_price or Decimal('0.00'))
	return price


def _track_activity(user, order):
	if not user or not user.is_authenticated:
		return
	try:
		from users.models_activity import Activity
		Activity.objects.create(
			user=user, activity_type='order',
			order_id=order.id, store=order.store,
		)
	except Exception:
		pass
