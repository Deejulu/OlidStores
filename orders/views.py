import hmac
import hashlib
import json
import requests
import logging
from decimal import Decimal
from django.core.cache import cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from django.conf import settings
from django.utils import timezone
from django.contrib import messages
from django.contrib.auth.decorators import login_required

logger = logging.getLogger(__name__)
from .models import Order, PaymentTransaction, CheckoutSettings, PaymentSettings
from .services import (
    InsufficientStockError,
    ProductUnavailable,
    StoreNotPurchasable,
    authoritative_prices,
    authoritative_total,
    place_order_group,
)
from stores.models import StoreStatus

from .utils import verify_paystack_reference as _verify_paystack_reference
# Replaced inline verifier with shared utils.verify_paystack_reference
# _verify_paystack_reference now returns the full JSON or None on error.

from django.contrib.auth.decorators import login_required

def _build_vendor_groups(vendor_groups, per_vendor_delivery):
	"""Convert the checkout's vendor grouping into the format `place_order_group` expects."""
	built = {}
	for store_id, group_data in vendor_groups.items():
		store = group_data['store']
		delivery = per_vendor_delivery.get(store_id, {})
		built[store] = {
			'store': store,
			'subtotal': group_data.get('subtotal', sum((i.subtotal for i in group_data['items']), Decimal('0.00'))),
			'items': group_data['items'],
			'delivery_fee': delivery.get('fee', Decimal('0.00')),
			'delivery_band': delivery.get('band'),
			'delivery_state': delivery.get('state', ''),
			'delivery_lga': delivery.get('lga', ''),
			'delivery_city': delivery.get('city', ''),
			'delivery_town': delivery.get('town', ''),
			'delivery_lga_source': delivery.get('lga_source', ''),
		}
	return built


def _delivery_profile(store):
	"""Return the customer-facing delivery summary for one shop.

	The cart and checkout must describe the shop that owns the line item, not a
	platform-wide delivery setting. Keep this small, read-only summary in one
	place so the two pages cannot drift apart.
	"""
	try:
		settings_obj = store.delivery_settings
	except Exception:
		settings_obj = None
	base_state = getattr(settings_obj, 'base_state', '') or ''
	base_lga = getattr(settings_obj, 'base_lga', '') or ''
	base_city = getattr(settings_obj, 'base_city', '') or ''
	additional_states = list(
		store.delivery_states.filter(is_active=True)
		.values_list('name', flat=True)
	)
	if base_state and base_state not in additional_states:
		additional_states.insert(0, base_state)

	coverage = {}
	covered_town_count = 0
	for delivery in store.town_delivery.filter(is_active=True).select_related('town__lga'):
		town = delivery.town
		lga = town.lga
		state_name = getattr(lga, 'state', '') or ''
		lga_name = getattr(lga, 'lga', '') or ''
		coverage.setdefault(state_name, {}).setdefault(lga_name, []).append(town.name)
		covered_town_count += 1

	return {
		'base_state': base_state,
		'base_lga': base_lga,
		'base_city': base_city,
		'covered_states': additional_states,
		'extra_states': [state for state in additional_states if state != base_state],
		'coverage': coverage,
		'extra_coverage': coverage,
		'covered_town_count': covered_town_count,
		'extra_towns': [town for lgas in coverage.values() for towns in lgas.values() for town in towns],
	}


def _delivery_profiles_for_items(items):
	"""Build one delivery profile per shop represented in a cart."""
	profiles = []
	seen = set()
	for item in items:
		store = item.product.store
		if store.pk in seen:
			continue
		seen.add(store.pk)
		profile = _delivery_profile(store)
		profile['store'] = store
		profiles.append(profile)
	return profiles


@login_required
def checkout_view(request):
	# ...existing code...
	cart = None
	items = []
	total = Decimal('0.00')
	# load admin-configured fees (fallback to settings or CheckoutSettings) - cached for 5 minutes
	from django.core.cache import cache
	cache.delete('checkout_settings')
	cs = CheckoutSettings.objects.order_by('-updated_at').first()
	if cs is None:
		cs = CheckoutSettings.objects.create(delivery_fee_24h=0.00, delivery_fee_2d=0.00)
	delivery_fee_24h = cs.delivery_fee_24h if cs else getattr(settings, 'DELIVERY_FEE_24H', 0)
	delivery_fee_2d = cs.delivery_fee_2d if cs else getattr(settings, 'DELIVERY_FEE_2D', 0)

	# load admin-managed payment options - cached for 5 minutes
	payment_settings = cache.get('payment_settings')
	if payment_settings is None:
		payment_settings = PaymentSettings.objects.first()
		cache.set('payment_settings', payment_settings, 300)
	enable_paystack = bool(settings.PAYSTACK_PUBLIC) and (payment_settings.enable_paystack if payment_settings else True)
	pay_on_delivery_max = payment_settings.pay_on_delivery_max if payment_settings else 100000.00
	enable_pay_on_delivery = payment_settings.enable_pay_on_delivery if payment_settings else False
	# Prefer SiteContent values if present (Manage Site Content integration)
	try:
		from core.models import SiteContent
		_sc = SiteContent.objects.filter(key='checkout').first()
		if _sc:
			# Only override if SiteContent explicitly sets a non-zero value
			if _sc.delivery_fee_24h is not None and float(_sc.delivery_fee_24h) != 0.0:
				delivery_fee_24h = _sc.delivery_fee_24h
			if _sc.delivery_fee_2d is not None and float(_sc.delivery_fee_2d) != 0.0:
				delivery_fee_2d = _sc.delivery_fee_2d
	except Exception:
		pass
	if request.user.is_authenticated:
		cart = Cart.objects.filter(user=request.user).first()
	else:
		session_key = request.session.session_key
		if not session_key:
			request.session.create()
			session_key = request.session.session_key
		cart = Cart.objects.filter(session_key=session_key, user=None).first()

	# Load items once with select_related to avoid N+1 queries
	if cart:
		items = list(cart.items.select_related('product', 'variant').all())

	# Block access if any cart item exceeds available stock or is critically low
	for item in items:
		if item.variant:
			# Check if stock is critically low
			if item.variant.stock <= 1:
				messages.error(request, f"'{item.variant.name}' is critically low in stock and cannot be ordered.")
				return redirect('orders:cart')
			if item.variant.stock < item.quantity:
				messages.error(request, f"Insufficient stock for {item.variant.name}. Please adjust your cart.")
				return redirect('orders:cart')
		else:
			# Check if stock is critically low
			if item.product.stock <= 1:
				messages.error(request, f"'{item.product.name}' is critically low in stock and cannot be ordered.")
				return redirect('orders:cart')
			if item.product.stock < item.quantity:
				messages.error(request, f"Insufficient stock for {item.product.name}. Please adjust your cart.")
				return redirect('orders:cart')
	
	# Validate cart prices (warn if prices have changed since item was added)
	price_changes = []
	for item in items:
		current_price = float(item.product.price)
		cart_price = float(item.price)
		if current_price != cart_price:
			price_changes.append({
				'product': item.product.name,
				'old_price': cart_price,
				'new_price': current_price,
				'difference': current_price - cart_price
			})
	
	# Display price change warnings (but allow checkout to proceed)
	for change in price_changes:
		if change['difference'] > 0:
			messages.warning(
				request,
				f"{change['product']} price increased from ₦{change['old_price']:.2f} to ₦{change['new_price']:.2f} (difference: +₦{change['difference']:.2f})"
			)
		else:
			messages.info(
				request,
				f"{change['product']} price decreased from ₦{change['old_price']:.2f} to ₦{change['new_price']:.2f} (difference: -₦{abs(change['difference']):.2f})"
			)

	# Group items by store for multi-vendor checkout AND cart display.
	vendor_groups = {}
	store_ids = {item.product.store_id for item in items}
	is_multi_vendor = len(store_ids) > 1
	if is_multi_vendor:
		for item in items:
			store = item.product.store
			if store.pk not in vendor_groups:
				vendor_groups[store.pk] = {'store': store, 'items': []}
			vendor_groups[store.pk]['items'].append(item)
		for _sid, _g in vendor_groups.items():
			_g['subtotal'] = sum((i.subtotal() for i in _g['items']), Decimal('0.00'))
		for _sid, _g in vendor_groups.items():
			_g['delivery_fee'] = Decimal('0.00')
	if is_multi_vendor:
		for item in items:
			store = item.product.store
			if store.pk not in vendor_groups:
				vendor_groups[store.pk] = {'store': store, 'items': []}
			vendor_groups[store.pk]['items'].append(item)

	# Pre-compute per-vendor subtotals for the template.
	for store_id, group_data in vendor_groups.items():
		group_data['subtotal'] = sum((item.subtotal() for item in group_data['items']), Decimal('0.00'))
	delivery_profiles = _delivery_profiles_for_items(items)

	# per_vendor_delivery is referenced by the context below regardless of the
	# request method, so initialise it before the POST branch rather than
	# inside it - a GET to /checkout/ would otherwise raise UnboundLocalError.
	per_vendor_delivery = {}
	if request.method == 'POST':
		# Delivery is priced per shop for multi-vendor carts, so the quote, the
		# dropdowns and the recorded fee all read each shop's own config.
		checkout_store = cart.store if cart and not is_multi_vendor else None
		payment_method = request.POST.get('payment_method')
		full_name = request.POST.get('full_name')
		phone = request.POST.get('phone')
		email = request.POST.get('email')
		delivery_address = request.POST.get('delivery_address')
		notes = request.POST.get('notes') or ''
		paystack_reference = request.POST.get('paystack_reference')

		if not items:
			messages.error(request, 'Your cart is empty.')
			return redirect('orders:cart')

		# Hide Pay on Delivery for multi-vendor carts: there is no single
		# payment to split, so the promise cannot be kept.
		if is_multi_vendor and payment_method == 'pay_on_delivery':
			messages.error(request, 'Pay on Delivery is not available for orders from multiple vendors.')
			return redirect('orders:checkout')

		if cart:
			# Priced ONCE, by the price contract, and handed to both the Paystack
			# check below and the order record. Computing them twice, even from the
			# same source, leaves a window in which a price change makes the
			# accepted payment and the stored order disagree.
			checkout_unit_prices = authoritative_prices(items)
			total = authoritative_total(items, checkout_unit_prices)

		# Zone-based delivery pricing: base x zone x size.
		# The customer may give a town, an LGA, a major city, or several. A town
		# outranks everything, and the LGA it carries is the one that counts.
		delivery_state = request.POST.get('delivery_state') or ''
		delivery_lga = request.POST.get('delivery_lga') or ''
		delivery_city = request.POST.get('delivery_city') or ''
		delivery_town = request.POST.get('delivery_town') or ''

		# The two escape hatches on the picker are not addresses. They mean "the
		# curated list did not have my place", which folds the customer back onto
		# the LGA picker - so the placeholder must not be stored as a city or a
		# town, and must not be sent to the pricing engine as one.
		if delivery_city == '__not_listed__':
			delivery_city = ''
		if delivery_town == '__not_listed__':
			delivery_town = ''
		# A town without its LGA cannot be resolved; city was removed from checkout
		# so the town pairs with state + LGA instead.
		if delivery_town and not delivery_lga:
			delivery_town = ''

		# Where the LGA came from, recorded on the order so it stays readable
		# after the picker changes shape. Defaulted up front so both the single
		# and the multi-vendor path carry it.
		delivery_lga_source = ''

		# The LGA is recomputed from the town server-side and the client's value
		# is discarded whenever a town is present. This is the single most
		# important line in the delivery flow: delivery_lga is an ordinary text
		# input, and without this a customer could post their way into a
		# cheaper band while the page showed them the honest one.
		if delivery_town:
			_resolved = resolve_location(
				delivery_state, delivery_lga, delivery_city,
				town=delivery_town, store=checkout_store,
			)
			delivery_lga_source = 'town'
			if _resolved[4]:
				delivery_lga = _resolved[4]
		elif delivery_lga:
			delivery_lga_source = 'lga'

		# For multi-vendor carts, price delivery per vendor. Any vendor that
		# cannot deliver to the address fails the whole checkout, naming that
		# vendor - we do not silently drop their items.
		per_vendor_delivery = {}
		delivery_band = None
		if is_multi_vendor:
			for store_id, group_data in vendor_groups.items():
				store = group_data['store']
				quote = calculate_delivery(
					group_data['items'], delivery_state, delivery_lga,
					delivery_city, town=delivery_town, store=store,
				)
				if not quote.is_available:
					messages.error(request, f'{store.name}: {quote.reason or "We could not work out a delivery price for that area."}')
					return redirect('orders:checkout')
				per_vendor_delivery[store_id] = {
					'fee': quote.amount,
					'band': quote.zone,
					# The customer picks the location once; every vendor in a
					# multi-vendor cart prices from that same destination.
					'town': delivery_town,
					'lga_source': delivery_lga_source,
				}
			delivery_fee = sum((v['fee'] for v in per_vendor_delivery.values()), Decimal('0.00'))
		else:
			quote = calculate_delivery(
				items, delivery_state, delivery_lga, delivery_city,
				town=delivery_town, store=checkout_store,
			)
			if not quote.is_available:
				messages.error(request, quote.reason or 'We could not work out a delivery price for that area.')
				return redirect('orders:checkout')
			delivery_fee = quote.amount
			delivery_band = quote.zone
			if checkout_store:
				per_vendor_delivery[checkout_store.pk] = {
					'fee': delivery_fee,
					'band': delivery_band,
					'town': delivery_town,
					'lga_source': delivery_lga_source,
				}

		order_fields = {
			'items': items,
			# The shop the cart belongs to. Without this the order silently
			# falls back to the platform store and the vendor's ledger stays
			# empty, while the customer's order history shows a shop they never
			# bought from.
			'store': checkout_store,
			'user': request.user,
			'full_name': full_name,
			'phone': phone,
			'email': email,
			'delivery_address': delivery_address,
			'delivery_fee': delivery_fee,
			'delivery_band': delivery_band,
			'delivery_state': delivery_state,
			'delivery_lga': delivery_lga,
			'delivery_city': delivery_city,
			# Snapshot as at the moment of ordering. Stored as text, not a
			# foreign key, so editing the curated list later can never rewrite
			# what a past order said it was delivering to.
			'delivery_town': delivery_town,
			'delivery_lga_source': delivery_lga_source,
		'notes': notes,
		'cart': cart,
		'split_code': (
			ensure_multi_vendor_split_group([
				(
					group_data['store'],
					group_data['subtotal'],
					per_vendor_delivery.get(store_id, {}).get('fee', Decimal('0.00')),
				)
				for store_id, group_data in vendor_groups.items()
			]) if is_multi_vendor else ensure_split_group_for_checkout(checkout_store, total, delivery_fee)
		),
		# The SAME figures used to verify the payment above.
		'unit_prices': checkout_unit_prices,
		'vendor_groups': _build_vendor_groups(vendor_groups, per_vendor_delivery) if is_multi_vendor else None,
	}

		if payment_method == 'pay_on_delivery':
			if not enable_pay_on_delivery:
				messages.error(request, 'Pay on Delivery is not enabled.')
				return redirect('orders:checkout')
			grand_total = total + (delivery_fee or Decimal('0.00'))
			if grand_total > pay_on_delivery_max:
				messages.error(request, f'Pay on Delivery is only available for orders up to \u20a6{pay_on_delivery_max:.2f}.')
				return redirect('orders:checkout')
			try:
				result = place_order_group(
					**order_fields,
					payment_method='pay_on_delivery',
					status='Pending',
				)
				group, created_orders = result if isinstance(result, tuple) else (result, [result])
			except InsufficientStockError as exc:
				messages.error(request, exc.message)
				return redirect('orders:cart')
			except (StoreNotPurchasable, ProductUnavailable) as exc:
				messages.error(request, exc.message)
				return redirect('orders:cart')
			messages.success(request, 'Pay on Delivery order submitted. Our team will contact you shortly.')
			if created_orders:
				return redirect('orders:order_confirmation', order_id=created_orders[0].id, token=created_orders[0].confirmation_token)
			return redirect('orders:order_confirmation', order_id=group.id, token=group.confirmation_token)

		if payment_method == 'paystack' and paystack_reference:
			# Fail fast before calling Paystack, then re-check under lock on commit.
			for item in items:
				if item.variant:
					if item.variant.stock < item.quantity:
						messages.error(request, f'Insufficient stock for {item.variant.name}. Please adjust your cart.')
						return redirect('orders:checkout')
				else:
					if item.product.stock < item.quantity:
						messages.error(request, f'Insufficient stock for {item.product.name}. Please adjust your cart.')
						return redirect('orders:checkout')
			# Verify with Paystack
			resp = _verify_paystack_reference(paystack_reference)
			if not resp or not resp.get('status'):
				messages.error(request, 'Payment verification failed. Please contact support.')
				return redirect('orders:checkout')
			data = resp.get('data', {})
			# Check transaction status and amount
			if data.get('status') != 'success':
				messages.error(request, 'Payment was not successful. Please try again or contact support.')
				return redirect('orders:checkout')
			# Reject non-NGN transactions (e.g. USD multi-currency)
			tx_currency = (data.get('currency') or 'NGN').upper()
			if tx_currency != 'NGN':
				messages.error(request, f'This store only accepts Nigerian Naira (\u20a6). Your payment was charged in {tx_currency}. Please contact support for a refund.')
				return redirect('orders:checkout')
			# Verify payment amount matches expected total (products + delivery)
			from decimal import ROUND_HALF_UP
			amount_kobo = int(data.get('amount', 0))
			expected_total = total + (delivery_fee or Decimal('0.00'))
			expected_kobo = int((expected_total * Decimal('100')).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
			if amount_kobo != expected_kobo:
				messages.error(request, 'Payment amount mismatch. Please contact support.')
				# Was redirect('checkout') — unnamespaced. It resolved only
				# because a top-level route happens to share that name, so the
				# error path depended on a coincidence.
				return redirect('orders:checkout')
			# Idempotency: skip if this reference already produced a complete order set.
			existing = PaymentTransaction.objects.filter(reference=paystack_reference).first()
			if existing and existing.order_group:
				group_orders = existing.order_group.orders.all()
				if group_orders.exists() and all(o.status != 'Pending' for o in group_orders):
					messages.success(request, 'Payment already processed. Thank you!')
					return redirect('orders:cart')
			elif existing and existing.order and existing.order.status != 'Pending':
				messages.success(request, 'Payment already processed. Thank you!')
				return redirect('orders:cart')
			try:
				result = place_order_group(
					**order_fields,
					payment_method='paystack',
					status='Processing',
					payment_reference=paystack_reference,
					payment_amount=(Decimal(amount_kobo) / Decimal('100')).quantize(Decimal('0.01')),
					payment_currency=data.get('currency', 'NGN'),
					payment_channel=data.get('channel') or (data.get('authorization') or {}).get('channel') or '',
					payment_raw=data,
				)
				group, created_orders = result if isinstance(result, tuple) else (result, [result])
			except InsufficientStockError as exc:
				messages.error(request, exc.message)
				return redirect('orders:cart')
			except (StoreNotPurchasable, ProductUnavailable) as exc:
				messages.error(request, exc.message)
				return redirect('orders:cart')
			messages.success(request, 'Payment verified and order created. Thank you!')
			if created_orders:
				return redirect('orders:order_confirmation', order_id=created_orders[0].id, token=created_orders[0].confirmation_token)
			return redirect('orders:order_confirmation', order_id=group.id, token=group.confirmation_token)
		# Reached when the method is unknown or a Paystack reference is missing.
		messages.error(request, 'Payment was not successful. Please try again or contact support.')
		return redirect('orders:checkout')

	bank_name = 'GTBank'
	account_name = 'OD Ltd'
	account_number = '0123456789'
	
	if cart and not items:
		items = list(cart.items.select_related('product', 'variant').all())
	if cart:
		total = sum(item.subtotal() for item in items)

	# Delivery is priced by the shop the cart belongs to, so the checkout page,
	# its dropdowns and the quote all read the same shop's configuration.
	if request.method != 'POST':
		checkout_store = cart.store if cart else None

	# Get bank transfer details from SiteContent
	try:
		from core.models import SiteContent
		_sc = SiteContent.objects.filter(key='checkout').first()
		if _sc:
			if _sc.bank_name:
				bank_name = _sc.bank_name
			if _sc.account_name:
				account_name = _sc.account_name
			if _sc.account_number:
				account_number = _sc.account_number
	except Exception:
		pass
		
	context = {
	'cart': cart,
	'items': items,
	'base_total': total,
	'total': total,  # may be adjusted on the client when delivery is selected
	'PAYSTACK_PUBLIC': settings.PAYSTACK_PUBLIC,
		'enable_paystack': enable_paystack,
		'enable_pay_on_delivery': enable_pay_on_delivery,
	'pay_on_delivery_max': pay_on_delivery_max,
	'delivery_fee_24h': delivery_fee_24h,
	'delivery_fee_2d': delivery_fee_2d,
	'selected_delivery_option': '2d',
	'delivery_states': available_states(checkout_store),
	'delivery_state': request.POST.get('delivery_state', '') if request.method == 'POST' else '',
	'delivery_lga': request.POST.get('delivery_lga', '') if request.method == 'POST' else '',
	'delivery_lgas': lgas_for_state(request.POST.get('delivery_state', ''), checkout_store) if request.method == 'POST' else [],
	'delivery_lgas_json': __import__('json').dumps(__import__('delivery.data_nigeria',fromlist=['NIGERIA_STATES']).NIGERIA_STATES),
	'delivery_town': request.POST.get('delivery_town', '') if request.method == 'POST' else '',
	'cart_size': largest_size_in_cart(items) if items else 'medium',
		'delivery_base_price': checkout_delivery_settings(checkout_store)[0].base_price,
		# The split code for this shop's charges. Empty unless payouts are wired,
		# the shop has a group, and the group is not stale.
		'paystack_split_code': ensure_split_group_for_checkout(
			checkout_store,
			total,
			checkout_delivery_settings(checkout_store)[0].base_price if checkout_store else None,
		),
		'is_multi_vendor': is_multi_vendor,
		'vendor_groups': vendor_groups,
	'delivery_profiles': delivery_profiles,
		'per_vendor_delivery': per_vendor_delivery if is_multi_vendor else {},
	'bank_name': bank_name,
	'account_name': account_name,
	'account_number': account_number,
	}
	# Flatten delivery fee into vendor_groups for template rendering without custom filters.
	if is_multi_vendor:
		for _store_id, _group_data in vendor_groups.items():
			_group_data['delivery_fee'] = per_vendor_delivery.get(_store_id, {}).get('fee', Decimal('0.00'))
	return render(request, 'orders/checkout.html', context)


def checkout_split_preview(request):
	"""Build the multi-vendor split before Paystack opens its payment modal."""
	if request.method != 'POST':
		return JsonResponse({'error': 'POST required.'}, status=405)

	if request.user.is_authenticated:
		cart = Cart.objects.filter(user=request.user).first()
	else:
		session_key = request.session.session_key
		cart = Cart.objects.filter(session_key=session_key, user=None).first() if session_key else None
	items = list(cart.items.select_related('product', 'variant').all()) if cart else []
	store_ids = {item.product.store_id for item in items}
	if len(store_ids) < 2:
		return JsonResponse({'error': 'This split preview is only for multi-vendor carts.'}, status=400)

	delivery_state = (request.POST.get('delivery_state') or '').strip()
	delivery_lga = (request.POST.get('delivery_lga') or '').strip()
	delivery_city = (request.POST.get('delivery_city') or '').strip()
	delivery_town = (request.POST.get('delivery_town') or '').strip()
	if delivery_city == '__not_listed__':
		delivery_city = ''
	if delivery_town == '__not_listed__':
		delivery_town = ''
	if delivery_town and not delivery_lga:
		delivery_town = ''
	if delivery_town:
		resolved = resolve_location(
			delivery_state, delivery_lga, delivery_city, town=delivery_town, store=None,
		)
		if resolved[4]:
			delivery_lga = resolved[4]

	groups = {}
	for item in items:
		groups.setdefault(item.product.store_id, {'store': item.product.store, 'items': []})['items'].append(item)

	splits = []
	total_delivery = Decimal('0.00')
	for group in groups.values():
		quote = calculate_delivery(
			group['items'], delivery_state, delivery_lga, delivery_city,
			town=delivery_town, store=group['store'],
		)
		if not quote.is_available:
			return JsonResponse({'error': f"{group['store'].name}: {quote.reason or 'Delivery is unavailable for that area.'}"}, status=400)
		goods_total = authoritative_total(group['items'], authoritative_prices(group['items']))
		splits.append((group['store'], goods_total, quote.amount))
		total_delivery += quote.amount

	split_code = ensure_multi_vendor_split_group(splits)
	if not split_code:
		return JsonResponse({
			'error': 'Automatic vendor payout is not ready for one or more shops. Please try again later or contact support.',
		}, status=503)
	return JsonResponse({'split_code': split_code, 'delivery_fee': str(total_delivery)})


@csrf_exempt
@require_POST
def paystack_webhook(request):
	# Reject webhooks when Paystack secret is not configured.
	secret = (getattr(settings, 'PAYSTACK_SECRET', '') or '').strip()
	if not secret:
		return HttpResponse(status=503)
	# Validate signature
	sig = request.headers.get('x-paystack-signature', '')
	body = request.body
	computed = hmac.new(secret.encode(), body, hashlib.sha512).hexdigest()
	if not sig or not hmac.compare_digest(computed, sig):
		return HttpResponse(status=400)
	try:
		payload = json.loads(body)
	except (ValueError, TypeError):
		return HttpResponse(status=400)
	if not isinstance(payload, dict):
		return HttpResponse(status=400)
	event = payload.get('event')
	data = payload.get('data') if isinstance(payload.get('data'), dict) else {}
	# Persist webhook for reliable processing without storing sensitive headers.
	_SAFE_HEADERS = {'content-type', 'user-agent', 'x-forwarded-for', 'x-paystack-signature'}
	safe_headers = {k: v for k, v in request.headers.items() if k.lower() in _SAFE_HEADERS}
	from .models import WebhookEvent
	ev = WebhookEvent.objects.create(
		provider='paystack',
		event_type=event or '',
		reference=data.get('reference'),
		payload=payload,
		headers=safe_headers,
	)
	# Process synchronously (safe) but allow reprocessing via management command when needed
	from .utils import process_paystack_webhook
	ok, msg = process_paystack_webhook(payload)
	ev.attempts = ev.attempts + 1
	ev.last_attempt = timezone.now()
	ev.response_text = msg or ''
	if ok:
		ev.processed = True
		ev.processed_at = timezone.now()
	ev.save()
	return HttpResponse(status=200)

from django.http import HttpResponse, HttpResponseRedirect, JsonResponse, Http404
from django.shortcuts import render, get_object_or_404, redirect
from django.urls import reverse
from products.models import Product, ProductVariant
from stores.models import StoreStatus
from delivery.services import (
    calculate as calculate_delivery,
    largest_size_in_cart,
    available_states,
    lgas_for_state,
    cities_for_state,
    resolve_location,
    _settings_for as checkout_delivery_settings,
)
from stores.payouts import (
    split_code_for_checkout as checkout_split_code,
    ensure_split_group_for_checkout,
    ensure_multi_vendor_split_group,
    split_enabled,
)
from .models import Cart, CartItem
from django.contrib import messages

def test_orders(request):
	return HttpResponse('Orders app is working!')

def cart_view(request):
	cart = None
	items = []
	total = 0
	if request.user.is_authenticated:
		cart = Cart.objects.filter(user=request.user).first()
	else:
		session_key = request.session.session_key
		if not session_key:
			request.session.create()
			session_key = request.session.session_key
		cart = Cart.objects.filter(session_key=session_key, user=None).first()
	if cart:
		items = cart.items.select_related('product', 'variant').all()
		total = sum(item.subtotal() for item in items)

	# Group items by store so the cart page can show a vendor breakdown
	# alongside the flat list. The same grouping feeds checkout.
	vendor_groups = {}
	if items:
		for item in items:
			store = item.product.store
			if store.pk not in vendor_groups:
				vendor_groups[store.pk] = {'store': store, 'items': []}
			vendor_groups[store.pk]['items'].append(item)
		for _sid, _g in vendor_groups.items():
			_g['subtotal'] = sum((i.subtotal() for i in _g['items']), Decimal('0.00'))
			store = _g['store']
			# Use the same shop-specific delivery summary as checkout.
			_g.update(_delivery_profile(store))

	return render(request, 'orders/cart.html', {
		'cart': cart,
		'items': items,
		'total': total,
		'vendor_groups': vendor_groups,
		'is_multi_vendor': len(vendor_groups) > 1,
		'single_group': next(iter(vendor_groups.values())) if len(vendor_groups) == 1 else None,
		'delivery_profiles': _delivery_profiles_for_items(items),
	})

def get_or_create_cart(request, store=None):
	"""Return the caller's cart, optionally binding it to a shop.

	A cart is only ever bound to a shop through this function, so there is one
	place to reason about what happens when the shop changes.
	"""
	if request.user.is_authenticated:
		cart, created = Cart.objects.get_or_create(user=request.user)
	else:
		session_key = request.session.session_key
		if not session_key:
			request.session.create()
			session_key = request.session.session_key
		cart, created = Cart.objects.get_or_create(session_key=session_key, user=None)
	if store is not None and cart.store_id is None:
		cart.store = store
		cart.save(update_fields=['store'])
	return cart


def _cart_conflict_payload(current_store_id, incoming_store):
	return {
		'success': False,
		'cart_conflict': True,
		'current_store_id': current_store_id,
		'incoming_store_id': incoming_store.pk,
		'incoming_store_name': incoming_store.name,
		'message': (
			f'You have items from another shop in your cart. Adding this '
			f'{incoming_store.name} item means starting a new cart and '
			'discarding the items you already have.'
		),
	}

def add_to_cart(request):
	# determine if we should treat this as AJAX early so we can suppress messages
	is_ajax = (request.headers.get('X-Requested-With') == 'XMLHttpRequest' or
			   request.META.get('HTTP_X_REQUESTED_WITH') == 'XMLHttpRequest')
	if request.method == 'POST':
		product_id = request.POST.get('product_id')
		variant_id = request.POST.get('variant_id') or request.POST.get('variant')
		quantity = int(request.POST.get('quantity', 1))
		product = get_object_or_404(Product, id=product_id)
		# The product's shop must be open. Without this a crafted POST naming any
		# product id adds it to the basket, bypassing the storefront entirely -
		# the storefront is not the only way in.
		from .services import _store_is_purchasable
		if not _store_is_purchasable(product.store):
			# The owner of a shop that is not yet open is allowed to put its
			# products in a cart while previewing their own storefront. Without
			# this, the Add to Cart button on a draft shop's own page always
			# failed, which reads as a broken button rather than a closed shop.
			# Scoped to the owner on purpose: a customer must still not be able
			# to order from a shop that has not been approved.
			previewing_own_shop = (
				request.user.is_authenticated
				and product.store.memberships.filter(user=request.user).exists()
			)
			if not previewing_own_shop:
				if is_ajax:
					# `message` as well as `error`: the storefront JavaScript
					# reads `data.message`, so returning only `error` made the
					# real reason disappear behind a generic "Could not add to
					# cart" with no way to tell what went wrong.
					return JsonResponse({
						'success': False,
						'error': 'This shop is not currently open for orders.',
						'message': 'This shop is not currently open for orders.',
					}, status=400)
				messages.error(request, f'{product.store.name} is not currently open for orders.')
				return redirect(request.META.get('HTTP_REFERER', 'products:shop'))
		# A product the operator has paused must not enter the basket. Checkout
		# refuses it too, but the storefront is not the only way in and a
		# customer should be told now rather than at payment.
		if not product.is_editable:
			message = f"'{product.name}' is no longer available."
			if is_ajax:
				# `message` as well as `error` - see the note above: the
				# storefront JavaScript only reads `data.message`.
				return JsonResponse({'success': False, 'error': message, 'message': message}, status=400)
			messages.error(request, message)
			return redirect(request.META.get('HTTP_REFERER', 'products:shop'))
		if product.store.status == StoreStatus.SUSPENDED:
			message = f"'{product.name}' is from a suspended shop and cannot be ordered."
			if is_ajax:
				return JsonResponse({'success': False, 'error': message, 'message': message}, status=400)
			messages.error(request, message)
			return redirect(request.META.get('HTTP_REFERER', 'products:shop'))
		variant = None
		price = product.price
		if variant_id:
			variant = get_object_or_404(ProductVariant, id=variant_id)
			if variant.product_id != product.id:
				# A variant belongs to exactly one product. Accepting another
				# product's variant here would write one shop's option onto
				# another shop's cart line.
				variant = None
			else:
				price += variant.additional_price
		cart = get_or_create_cart(request)

		# Multi-vendor cart: keep items from every vendor.
		if cart.store_id and cart.store_id != product.store_id:
			if not split_enabled():
				message = 'Multi-vendor checkout is not available.'
				if is_ajax:
					return JsonResponse({'success': False, 'error': message, 'message': message}, status=400)
				messages.error(request, message)
				return redirect(request.META.get('HTTP_REFERER', 'products:shop'))
			# SPLIT_ENABLED is on: keep the existing items so the customer
			# can check out from multiple vendors in one order. The cart
			# store stays as-is; checkout groups by product.store_id.
		elif cart.store_id is None:
			cart.store = product.store
			cart.save(update_fields=['store'])

		# enforce stock limits
		available_stock = variant.stock if variant else product.stock
		
		if available_stock <= 0:
			msg = f"'{product.name}' is out of stock."
			if not is_ajax:
				messages.error(request, msg)
			if is_ajax:
				return JsonResponse({'success': False, 'message': msg, 'cart_count': cart.total_items(), 'available_stock': available_stock})
			return redirect(request.META.get('HTTP_REFERER', 'products:shop'))
		
		# Block if stock is critically low (≤ 1)
		if available_stock <= 1:
			msg = f"'{product.name}' is critically low in stock and unavailable for orders."
			if not is_ajax:
				messages.error(request, msg)
			if is_ajax:
				return JsonResponse({'success': False, 'message': msg, 'cart_count': cart.total_items(), 'available_stock': available_stock})
			return redirect(request.META.get('HTTP_REFERER', 'products:shop'))
		# Check if item already exists
		cart_item = CartItem.objects.filter(cart=cart, product=product, variant=variant).first()
		existing_qty = cart_item.quantity if cart_item else 0
		space_left = available_stock - existing_qty
		if space_left <= 0:
			msg = f"Insufficient stock for '{product.name}'. Only {available_stock} left."
			if not is_ajax:
				messages.error(request, msg)
			if is_ajax:
				return JsonResponse({'success': False, 'message': msg, 'cart_count': cart.total_items(), 'available_stock': available_stock})
			return redirect(request.META.get('HTTP_REFERER', 'products:shop'))
		# determine actual addition amount
		add_qty = min(quantity, space_left)
		partial = add_qty < quantity
		if cart_item:
			cart_item.quantity += add_qty
			cart_item.save()
		else:
			CartItem.objects.create(cart=cart, product=product, variant=variant, quantity=add_qty, price=price)
		# Keep cart.store consistent with the items it actually holds: a single
		# store when every item is from one shop, None for a mixed cart.
		distinct_stores = set(cart.items.values_list('product__store_id', flat=True))
		if len(distinct_stores) == 1:
			new_store_id = distinct_stores.pop()
			if cart.store_id != new_store_id:
				cart.store_id = new_store_id
				cart.save(update_fields=['store'])
		elif cart.store_id is not None:
			cart.store = None
			cart.save(update_fields=['store'])
		# Track add to cart activity
		user = request.user
		if user.is_authenticated:
			try:
				from users.models_activity import Activity
				Activity.objects.create(
					user=user, activity_type='cart_add',
					product=product, store=product.store,
				)
			except Exception:
				pass
		if partial:
			msg = f"Only {add_qty} of '{product.name}' added due to limited stock (only {available_stock} available)."
			if not is_ajax:
				messages.warning(request, msg)
		else:
			msg = f"'{product.name}' added to cart."
			if not is_ajax:
				messages.success(request, msg)
		# Support both request.headers and the WSGI META key used by the test client
		if is_ajax:
			# remaining stock available for additional adds (inventory not decremented until checkout)
			remaining_stock = max(0, available_stock - (existing_qty + add_qty))
			return JsonResponse({
				'success': True,
				'message': msg,
				'partial': partial,
				'cart_count': cart.total_items(),
				'remaining_stock': remaining_stock,
				'available_stock': available_stock
			})
		return redirect(request.META.get('HTTP_REFERER', 'products:shop'))
	return redirect('products:shop')


def bulk_add_to_cart(request):
	"""Add multiple products to the cart at once. Expects POST with 'product_ids' as a list and optional 'quantity'.

	A cart belongs to exactly one shop, so a bulk add spanning two shops is
	refused rather than half-applied, and products from a shop that is not
	open for orders are never added. Both checks happen here because a hand
	crafted POST can name any product id, and the only other gate is at
	checkout - by which point the basket would already have been filled.
	"""
	is_ajax = (request.headers.get('X-Requested-With') == 'XMLHttpRequest' or
			    request.META.get('HTTP_X_REQUESTED_WITH') == 'XMLHttpRequest')
	if request.method == 'POST':
		ids = request.POST.getlist('product_ids')
		quantity = int(request.POST.get('quantity', 1))
		if not ids:
			if not is_ajax:
				messages.warning(request, 'No products selected.')
			return redirect(request.META.get('HTTP_REFERER', 'products:shop'))

		products = list(Product.objects.filter(id__in=ids))  # scoping:ignore ids come from the page and every shop is checked on the next lines
		shop_ids = {product.store_id for product in products}
		if len(shop_ids) > 1:
			messages.warning(
				request,
				'Those products are from different shops. Add them from one shop at a time.',
			)
			return redirect(request.META.get('HTTP_REFERER', 'products:shop'))
		if products:
			from .services import _store_is_purchasable
			if not _store_is_purchasable(products[0].store):
				messages.warning(
					request,
					f'{products[0].store.name} is not currently open for orders.',
				)
				return redirect(request.META.get('HTTP_REFERER', 'products:shop'))
			paused = [p.name for p in products if not p.is_editable]
			if paused:
				messages.warning(
					request,
					'No longer available: ' + ', '.join(paused) + '.',
				)
				return redirect(request.META.get('HTTP_REFERER', 'products:shop'))

		cart = get_or_create_cart(request)

		if products:
			store = products[0].store
			if store.status == StoreStatus.SUSPENDED:
				messages.warning(
					request,
					f'{store.name} is suspended and cannot receive new orders.',
				)
				return redirect(request.META.get('HTTP_REFERER', 'products:shop'))
			if cart.store_id and cart.store_id != store.pk:
				if not split_enabled():
					messages.error(request, 'Multi-vendor checkout is not available.')
					return redirect(request.META.get('HTTP_REFERER', 'products:shop'))
				# SPLIT_ENABLED is on: keep existing items so the customer
				# can check out from multiple vendors in one order.
			elif cart.store_id is None:
				cart.store = store
				cart.save(update_fields=['store'])

		added = 0
		for pid in ids:
			product = next((p for p in products if str(p.pk) == str(pid)), None)
			if product is None:
				continue
			available_stock = product.stock
			if available_stock <= 0:
				# skip out-of-stock items
				continue
			cart_item = CartItem.objects.filter(cart=cart, product=product).first()
			existing_qty = cart_item.quantity if cart_item else 0
			space_left = available_stock - existing_qty
			if space_left <= 0:
				continue
			add_qty = min(quantity, space_left)
			if cart_item:
				cart_item.quantity += add_qty
				cart_item.save()
			else:
				CartItem.objects.create(cart=cart, product=product, quantity=add_qty, price=product.price)
			added += 1
		# Track bulk add activity
		user = request.user
		if user.is_authenticated and added:
			try:
				from users.models_activity import Activity
				for pid in ids:
					try:
						prod = next((p for p in products if str(p.pk) == str(pid)), None)
						if prod is None:
							continue
						Activity.objects.create(
							user=user, activity_type='cart_add',
							product=prod, store=prod.store,
						)
					except Exception:
						pass
			except Exception:
				pass
		messages.success(request, f'{added} product(s) added to cart.')
		return redirect(request.META.get('HTTP_REFERER', 'products:shop'))
	return redirect('products:shop')

def _owned_cart_item(request, item_id):
	"""Fetch a cart line that belongs to THIS requester's cart.

	A cart line used to be fetched by primary key alone, so any customer who
	learned an item id could increment, decrement or delete somebody else's
	basket. The lookup is scoped to the caller's own cart here, and a line that
	is not theirs is a 404 rather than a 403, so its existence is not confirmed.
	"""
	cart = get_or_create_cart(request)
	if cart is None:
		raise Http404('No such cart item.')
	return get_object_or_404(
		CartItem.objects.select_related('product', 'variant'),
		id=item_id,
		cart=cart,
	)


def cart_update_view(request):
	"""Handles increment/decrement/remove actions on cart items. Returns JSON for AJAX requests, otherwise redirects."""
	if request.method == 'POST':
		item_id = request.POST.get('item_id')
		vendor_id = request.POST.get('vendor_id')
		action = request.POST.get('action')
		# Handle vendor-level removal
		if action == 'remove_vendor' and vendor_id:
			cart = get_or_create_cart(request)
			if cart:
				items_removed = cart.items.filter(product__store_id=vendor_id).count()
				cart.items.filter(product__store_id=vendor_id).delete()
				# Recompute cart totals and keep cart.store accurate
				items = list(cart.items.select_related('product').all())
				remaining_store_ids = {i.product.store_id for i in items if i.product_id}
				if not remaining_store_ids:
					cart.store = None
					cart.save(update_fields=['store'])
				elif len(remaining_store_ids) == 1:
					only_store_id = next(iter(remaining_store_ids))
					if cart.store_id != only_store_id:
						cart.store_id = only_store_id
						cart.save(update_fields=['store'])
				total = sum(i.subtotal() for i in items) if items else 0
				cart_count = sum(i.quantity for i in items) if items else 0
				is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest' or request.META.get('HTTP_X_REQUESTED_WITH') == 'XMLHttpRequest'
				if is_ajax:
					return JsonResponse({
						'success': True,
						'action': 'remove_vendor',
						'vendor_id': vendor_id,
						'items_removed': items_removed,
						'cart_total': float(total),
						'cart_count': cart_count,
					})
				return redirect('orders:cart')
		# Handle item-level actions
		elif item_id:
			item = _owned_cart_item(request, item_id)
			# Perform action
			if action == 'increment':
				available_stock = item.variant.stock if item.variant else item.product.stock
				if item.quantity < available_stock:
					item.quantity += 1
					item.save()
			elif action == 'decrement':
				if item.quantity > 1:
					item.quantity -= 1
					item.save()
			elif action == 'remove':
				item.delete()
				# Recompute cart.store so it matches the remaining items.
				cart = get_or_create_cart(request)
				distinct_stores = set(cart.items.values_list('product__store_id', flat=True))
				if len(distinct_stores) == 1:
					new_store_id = distinct_stores.pop()
					if cart.store_id != new_store_id:
						cart.store_id = new_store_id
						cart.save(update_fields=['store'])
				elif cart.store_id is not None:
					cart.store = None
					cart.save(update_fields=['store'])
			# If AJAX, return JSON with updated totals
			is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest' or request.META.get('HTTP_X_REQUESTED_WITH') == 'XMLHttpRequest'
			if is_ajax:
				# recompute cart totals
				cart = get_or_create_cart(request)
				items = cart.items.all() if cart else []
				total = sum(i.subtotal() for i in items) if items else 0
				cart_count = sum(i.quantity for i in items) if items else 0
				# If the item was removed, set quantity and subtotal to 0
				if action == 'remove':
					qty = 0
					item_subtotal = 0
				else:
					qty = item.quantity if item and hasattr(item, 'quantity') else 0
					item_subtotal = float(item.subtotal()) if item and hasattr(item, 'subtotal') else 0
				response = {
					'success': True,
					'item_id': item_id,
					'quantity': qty,
					'item_subtotal': item_subtotal,
					'cart_total': float(total),
					'cart_count': cart_count,
				}
				return JsonResponse(response)
			# Non-AJAX fallback
			return redirect('orders:cart')
	return redirect('orders:cart')


def cart_clear_view(request):
	"""Empty the whole cart in one action.

	A cart belongs to one shop, so a customer who wants to buy from a different
	shop has to get rid of everything first. Until this existed the only way was
	to remove each line with its own trash button, which is a miserable thing to
	ask of someone mid-purchase.

	POST only: emptying a basket is destructive, so it must not be reachable by
	a link someone can click or a crawler can follow.
	"""
	if request.method != 'POST':
		return redirect('orders:cart')

	cart = get_or_create_cart(request)
	removed = 0
	if cart is not None:
		removed = cart.items.count()
		cart.items.all().delete()
		# The shop binding goes with the contents. Leaving it would make the
		# next add from the same shop look like a conflict against an empty
		# basket, and an empty cart is treated as unbound.
		if cart.store_id:
			cart.store = None
			cart.save(update_fields=['store'])

	is_ajax = (
		request.headers.get('X-Requested-With') == 'XMLHttpRequest'
		or request.META.get('HTTP_X_REQUESTED_WITH') == 'XMLHttpRequest'
	)
	if is_ajax:
		return JsonResponse({
			'success': True,
			'removed': removed,
			'cart_total': 0,
			'cart_count': 0,
		})
	return redirect('orders:cart')


def validate_cart_items(request):
	"""
	AJAX endpoint to validate cart items against current product state.
	Returns JSON with:
	- Validation status for each item (in stock, out of stock, quantity exceeds available)
	- Price differences (current vs cart price)
	- Out of stock warnings
	- Quantity adjustment suggestions
	"""
	cart = get_or_create_cart(request)
	items = cart.items.all() if cart else []
	
	validation_result = {
		'success': True,
		'valid': True,  # True if all items are valid
		'items': [],
		'warnings': [],
		'messages': []
	}
	
	for cart_item in items:
		item_validation = {
			'item_id': cart_item.id,
			'product_id': cart_item.product.id if cart_item.product else None,
			'variant_id': cart_item.variant.id if cart_item.variant else None,
			'product_name': cart_item.product.name if cart_item.product else 'Unknown',
			'cart_quantity': cart_item.quantity,
			'cart_price': float(cart_item.price),
			'is_valid': True,
			'issues': []
		}
		
		try:
			# Check product availability
			product = cart_item.product
			if not product:
				item_validation['is_valid'] = False
				item_validation['issues'].append('Product no longer available')
				validation_result['valid'] = False
				validation_result['items'].append(item_validation)
				continue
			
			# Check current stock
			current_stock = cart_item.variant.stock if cart_item.variant else product.stock
			
			if current_stock <= 0:
				item_validation['is_valid'] = False
				item_validation['issues'].append('Out of stock')
				validation_result['valid'] = False
				validation_result['warnings'].append(
					f"{cart_item.product.name}: No longer in stock"
				)
			elif current_stock < cart_item.quantity:
				item_validation['is_valid'] = False
				item_validation['issues'].append(
					f'Only {current_stock} available (requested {cart_item.quantity})'
				)
				item_validation['available_quantity'] = current_stock
				validation_result['valid'] = False
				validation_result['warnings'].append(
					f"{cart_item.product.name}: Only {current_stock} available"
				)
			elif current_stock <= 1:
				item_validation['is_valid'] = False
				item_validation['issues'].append('Critically low stock - unavailable for orders')
				validation_result['valid'] = False
				validation_result['warnings'].append(
					f"{cart_item.product.name}: Critically low in stock and unavailable for orders"
				)
			
			item_validation['available_quantity'] = current_stock
			
			# Check price changes
			current_price = float(product.price)
			if current_price != float(cart_item.price):
				item_validation['price_changed'] = True
				item_validation['current_price'] = current_price
				item_validation['price_difference'] = current_price - float(cart_item.price)
				
				old_subtotal = float(cart_item.price) * cart_item.quantity
				new_subtotal = current_price * cart_item.quantity
				subtotal_diff = new_subtotal - old_subtotal
				
				if subtotal_diff > 0:
					validation_result['warnings'].append(
						f"{cart_item.product.name}: Price increased by ₦{subtotal_diff:.2f}"
					)
				else:
					validation_result['messages'].append(
						f"{cart_item.product.name}: Price decreased by ₦{abs(subtotal_diff):.2f}"
					)
		
		except Exception as e:
			item_validation['is_valid'] = False
			item_validation['issues'].append(f'Error validating item: {str(e)}')
			validation_result['valid'] = False
		
		validation_result['items'].append(item_validation)
	
	if validation_result['valid']:
		validation_result['message'] = 'All items are valid and ready for checkout'
	else:
		validation_result['message'] = f'Found {len([i for i in validation_result["items"] if not i["is_valid"]])} issue(s) with cart items'
	
	return JsonResponse(validation_result)


def order_confirmation_view(request, order_id, token):
    order = get_object_or_404(Order, id=order_id)
    if order.confirmation_token != token:
        if request.user.is_authenticated and order.user == request.user:
            pass
        else:
            return redirect('core:home')
    if request.user.is_authenticated and order.user and order.user != request.user:
        return redirect('core:home')
    items = order.items.select_related('product', 'variant').all()
    payment_method = order.payment_method
    payment_status = 'success' if order.status in ('Processing', 'Shipped', 'Delivered', 'Completed') else 'pending'
    bank_name = 'GTBank'
    account_name = 'OD Ltd'
    account_number = '0123456789'
    try:
        from core.models import SiteContent
        _sc = SiteContent.objects.filter(key='checkout').first()
        if _sc:
            if _sc.bank_name:
                bank_name = _sc.bank_name
            if _sc.account_name:
                account_name = _sc.account_name
            if _sc.account_number:
                account_number = _sc.account_number
    except Exception:
        pass
    context = {
        'order': order,
        'items': items,
        'payment_method': payment_method,
        'payment_status': payment_status,
        'bank_name': bank_name,
        'account_name': account_name,
        'account_number': account_number,
        'token': token,
    }
    return render(request, 'orders/order_success.html', context)


def group_confirmation_view(request, token):
    """Show confirmation for a multi-vendor order group."""
    from .models import OrderGroup
    group = get_object_or_404(OrderGroup, confirmation_token=token)
    orders = group.orders.select_related('store').prefetch_related('items__product', 'items__variant').all()
    payment_method = orders[0].payment_method if orders else ''
    payment_status = 'success' if group.status in ('Processing', 'Shipped', 'Delivered', 'Completed') else 'pending'
    bank_name = 'GTBank'
    account_name = 'OD Ltd'
    account_number = '0123456789'
    try:
        from core.models import SiteContent
        _sc = SiteContent.objects.filter(key='checkout').first()
        if _sc:
            if _sc.bank_name:
                bank_name = _sc.bank_name
            if _sc.account_name:
                account_name = _sc.account_name
            if _sc.account_number:
                account_number = _sc.account_number
    except Exception:
        pass
    context = {
        'group': group,
        'orders': orders,
        'payment_method': payment_method,
        'payment_status': payment_status,
        'bank_name': bank_name,
        'account_name': account_name,
        'account_number': account_number,
        'token': token,
        'total_goods': sum((o.total for o in orders), Decimal('0.00')),
        'total_delivery': sum((o.delivery_fee for o in orders), Decimal('0.00')),
    }
    return render(request, 'orders/group_success.html', context)


def download_order_pdf(request, order_id, token):
    """Generate a downloadable PDF confirmation/invoice for an order (server-side via reportlab)."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer, Table,
                                    TableStyle, HRFlowable)
    from reportlab.lib.enums import TA_CENTER

    order = get_object_or_404(Order, id=order_id)

    # Same access control as the confirmation page
    if order.confirmation_token != token:
        if request.user.is_authenticated and order.user == request.user:
            pass
        else:
            return redirect('core:home')
    if request.user.is_authenticated and order.user and order.user != request.user:
        return redirect('core:home')

    items = order.items.select_related('product', 'variant').all()

    def money(value):
        try:
            return 'NGN ' + '{:,.2f}'.format(float(value))
        except (TypeError, ValueError):
            return '-'

    payment_method_label = {
        'paystack': 'Paystack',
        'manual': 'Bank Transfer',
        'pay_on_delivery': 'Pay on Delivery',
    }.get(order.payment_method, (order.payment_method or '').capitalize() or 'N/A')

    payment_status = 'Confirmed' if order.status in ('Processing', 'Shipped', 'Delivered', 'Completed') else 'Processing'
    delivery_option = order.get_delivery_option_display() if hasattr(order, 'get_delivery_option_display') else (order.delivery_option or '-')

    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = 'attachment; filename="OlidStores_Order_%s.pdf"' % order.number

    brand = colors.HexColor('#8B7355')
    gold = colors.HexColor('#D4AF37')
    dark = colors.HexColor('#1f2937')
    light = colors.HexColor('#f3f4f6')
    grey = colors.HexColor('#6b7280')

    doc = SimpleDocTemplate(
        response, pagesize=A4,
        leftMargin=18 * mm, rightMargin=18 * mm,
        topMargin=18 * mm, bottomMargin=18 * mm,
        title='Olid Stores Order %s' % order.number,
    )
    base = getSampleStyleSheet()
    title_style = ParagraphStyle('TitleX', parent=base['Title'], textColor=brand, fontSize=22, spaceAfter=2)
    sub_style = ParagraphStyle('SubX', parent=base['Normal'], textColor=grey, fontSize=10, alignment=TA_CENTER)
    h_style = ParagraphStyle('HX', parent=base['Heading3'], textColor=dark, fontSize=12, spaceBefore=10, spaceAfter=4)
    normal = ParagraphStyle('NX', parent=base['Normal'], fontSize=9.5, leading=13)
    small = ParagraphStyle('SX', parent=base['Normal'], fontSize=8.5, textColor=grey, leading=11)
    cell = ParagraphStyle('CX', parent=base['Normal'], fontSize=9, leading=12)

    story = []
    story.append(Paragraph('OLID STORES', title_style))
    story.append(Paragraph('Order Confirmation', sub_style))
    story.append(Spacer(1, 6))
    story.append(HRFlowable(width='100%', thickness=2, color=gold))
    story.append(Spacer(1, 10))

    meta = [
        ['Order Number', order.number, 'Date', order.created_at.strftime('%B %d, %Y')],
        ['Order Status', order.status, 'Payment', '%s (%s)' % (payment_method_label, payment_status)],
    ]
    meta_tbl = Table(meta, colWidths=[33 * mm, 52 * mm, 28 * mm, 61 * mm])
    meta_tbl.setStyle(TableStyle([
        ('FONT', (0, 0), (-1, -1), 'Helvetica', 9),
        ('FONT', (0, 0), (0, -1), 'Helvetica-Bold', 9),
        ('FONT', (2, 0), (2, -1), 'Helvetica-Bold', 9),
        ('TEXTCOLOR', (0, 0), (0, -1), grey),
        ('TEXTCOLOR', (2, 0), (2, -1), grey),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ('LINEBELOW', (0, 0), (-1, -1), 0.4, light),
    ]))
    story.append(meta_tbl)
    story.append(Spacer(1, 8))

    from xml.sax.saxutils import escape as xml_escape
    story.append(Paragraph('Order Items', h_style))
    data = [['Product', 'Qty', 'Unit Price', 'Subtotal']]
    for it in items:
        name = it.product.name if it.product else 'Deleted product'
        if it.variant:
            name += ' (%s)' % it.variant.name
        unit = money(it.subtotal() / it.quantity) if it.quantity else money(it.subtotal())
        data.append([
            Paragraph(xml_escape(name), cell),
            str(it.quantity),
            Paragraph(xml_escape(unit), cell),
            Paragraph(xml_escape(money(it.subtotal())), cell),
        ])
    items_tbl = Table(data, colWidths=[90 * mm, 18 * mm, 33 * mm, 33 * mm], repeatRows=1)
    items_tbl.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), brand),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONT', (0, 0), (-1, 0), 'Helvetica-Bold', 9),
        ('FONT', (0, 1), (-1, -1), 'Helvetica', 9),
        ('ALIGN', (1, 0), (1, -1), 'CENTER'),
        ('ALIGN', (2, 0), (-1, -1), 'RIGHT'),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, light]),
        ('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#e5e7eb')),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
        ('LEFTPADDING', (0, 0), (-1, -1), 6),
    ]))
    story.append(items_tbl)
    story.append(Spacer(1, 8))

    totals = [['Subtotal', money(order.total)]]
    if order.delivery_fee:
        totals.append(['Delivery Fee (%s)' % delivery_option, money(order.delivery_fee)])
    totals.append(['Grand Total', money(order.grand_total())])
    tot_tbl = Table(totals, colWidths=[120 * mm, 54 * mm])
    tot_tbl.setStyle(TableStyle([
        ('FONT', (0, 0), (-1, -1), 'Helvetica', 9.5),
        ('ALIGN', (1, 0), (1, -1), 'RIGHT'),
        ('TOPPADDING', (0, 0), (-1, -1), 3),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
        ('LINEABOVE', (0, -1), (-1, -1), 1, gold),
        ('FONT', (0, -1), (-1, -1), 'Helvetica-Bold', 11),
        ('TEXTCOLOR', (0, -1), (-1, -1), brand),
    ]))
    story.append(tot_tbl)
    story.append(Spacer(1, 10))

    story.append(Paragraph('Delivery Details', h_style))
    deliv = [
        ['Full Name', order.full_name or '-'],
        ['Phone', order.phone or '-'],
        ['Delivery Option', delivery_option],
        ['Address', order.delivery_address or '-'],
    ]
    if order.notes:
        deliv.append(['Notes', order.notes])
    deliv_tbl = Table(deliv, colWidths=[40 * mm, 134 * mm])
    deliv_tbl.setStyle(TableStyle([
        ('FONT', (0, 0), (0, -1), 'Helvetica-Bold', 9),
        ('FONT', (1, 0), (1, -1), 'Helvetica', 9),
        ('TEXTCOLOR', (0, 0), (0, -1), grey),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ('LINEBELOW', (0, 0), (-1, -1), 0.4, light),
    ]))
    story.append(deliv_tbl)
    story.append(Spacer(1, 14))

    story.append(HRFlowable(width='100%', thickness=0.5, color=light))
    story.append(Spacer(1, 6))
    story.append(Paragraph(
        'Thank you for shopping with Olid Stores. For support, contact support@olidstores.com or +234 800 000 0000.',
        small))

    doc.build(story)
    return response

from django.contrib.auth.decorators import login_required
from .models import Order

@login_required
def order_history_view(request):
    orders = Order.objects.filter(user=request.user).order_by('-created_at')
    search_query = request.GET.get('search', '')
    if search_query:
        from django.db.models import Q
        orders = orders.filter(
            Q(id__icontains=search_query) |
            Q(status__icontains=search_query) |
            Q(tracking_number__icontains=search_query)
        )
    return render(request, 'orders/order_history.html', {'orders': orders, 'search_query': search_query})

@login_required
def order_detail_view(request, order_id):
    order = get_object_or_404(Order, id=order_id, user=request.user)
    return render(request, 'orders/order_detail.html', {'order': order})
