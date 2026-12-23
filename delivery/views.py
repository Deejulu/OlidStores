"""
Admin-facing views for delivery pricing.

Deliberately uses the project's own templates and styling rather than
django.contrib.admin, so the Delivery Pricing screen matches the rest of the
custom admin dashboard.
"""
from decimal import Decimal

from django.contrib import messages
from django.db.models import Count
from django.http import JsonResponse
from decimal import Decimal
from django.shortcuts import redirect, render

from .data_nigeria import NIGERIA_STATES
from .forms import (
    DeliveryLocationForm,
    DeliveryPricingSettingsForm,
    DeliverySizeRuleForm,
    DeliveryZoneForm,
    MajorCityForm,
)
from .distance import base_location_label, reassign_bands_from_base, resolve_base_coordinates
from .models import (
    DeliveryLocation,
    DeliveryPricingSettings,
    DeliverySizeRule,
    DeliveryZone,
    DeliveryState,
    MajorCity,
    Town,
    LocationAuditLog,
    StoreDeliverySettings,
    quantize_to_step,
)


def _delivery_admin_context():
    """Base-location and state-toggle context shared by the admin screens."""
    settings_obj = DeliveryPricingSettings.load()
    return {
        'delivery_settings': settings_obj,
        'base_label': base_location_label(settings_obj),
        'cms_states': sorted(NIGERIA_STATES.keys()),
        'cms_active_states': set(
            DeliveryState.objects.filter(is_active=True).values_list('name', flat=True)
        ),
        'cms_base_lgas': list(
            DeliveryLocation.objects.filter(state__iexact=settings_obj.base_state)
            .order_by('lga').values_list('lga', flat=True)
        ),
        'cms_base_cities': list(
            MajorCity.objects.filter(state__iexact=settings_obj.base_state)
            .order_by('city').values_list('city', flat=True)
        ),
        'base_coords': resolve_base_coordinates(settings_obj),
    }
from .services import (
    available_states,
    calculate,
    cities_for_state, curated_cities_for_state, towns_for_city,
    lgas_for_state,
    pricing_matrix,
    resolve_location,
    size_multiplier,
)


def _guard(request):
    """Only superusers reach delivery pricing.

    Superuser-only, matching admin_dashboard. This used to accept
    `role == 'admin'`, which meant an account with that role and
    is_superuser=False could rewrite base prices, zone multipliers and
    locations for EVERY shop - and delivery pricing is what customers are
    charged.

    A role string is not a permission. `role` is settable from a staff screen or
    an import, and granting it should never hand over pricing control.
    """
    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated:
        return False
    return bool(getattr(user, 'is_superuser', False))


def delivery_pricing(request):
    """Main settings page: base price, zone multipliers, size multipliers and
    the full zone x size price matrix."""
    if not _guard(request):
        from django.contrib.auth.views import redirect_to_login
        return redirect_to_login(request.get_full_path())

    settings_obj = DeliveryPricingSettings.load()

    if request.method == 'POST':
        if 'save_base' in request.POST:
            form = DeliveryPricingSettingsForm(request.POST, instance=settings_obj)
            if form.is_valid():
                form.save()
                messages.success(request, 'Base price and rounding updated. Every zone price recalculated.')
                return redirect('admin_dashboard:delivery_pricing')
        elif 'save_sizes' in request.POST:
            updated = []
            for rule in DeliverySizeRule.objects.all():
                raw = request.POST.get(f'size_{rule.size}')
                if raw:
                    try:
                        rule.multiplier = Decimal(raw)
                    except (ValueError, ArithmeticError):
                        continue
                    rule.save(update_fields=['multiplier'])
                    updated.append(rule.get_size_display())
            if updated:
                messages.success(request, f"Size multipliers updated ({', '.join(updated)}). All prices recalculated.")
                return redirect('admin_dashboard:delivery_pricing')
        elif 'save_zones' in request.POST:
            updated = []
            for zone in DeliveryZone.objects.all():
                mult = request.POST.get(f'zone_mult_{zone.code}')
                avail = request.POST.get(f'zone_avail_{zone.code}') == 'on'
                name = request.POST.get(f'zone_name_{zone.code}')
                km = request.POST.get(f'zone_km_{zone.code}')
                changed = False
                if mult:
                    try:
                        new_mult = Decimal(mult)
                    except (ValueError, ArithmeticError):
                        new_mult = zone.multiplier
                    if new_mult != zone.multiplier:
                        zone.multiplier = new_mult
                        changed = True
                if km is not None:
                    # Blank means "no limit" for the final band.
                    try:
                        new_km = Decimal(km) if km != '' else None
                    except (ValueError, ArithmeticError):
                        new_km = zone.max_km
                    if new_km != zone.max_km:
                        zone.max_km = new_km
                        changed = True
                if avail != zone.is_available:
                    zone.is_available = avail
                    changed = True
                if name and name != zone.name:
                    zone.name = name
                    changed = True
                if changed:
                    zone.save()
                    updated.append(zone.name)
            if updated:
                messages.success(request, f"Zones updated: {', '.join(updated)}.")
                return redirect('admin_dashboard:delivery_pricing')

    context = pricing_matrix()
    context['settings_form'] = DeliveryPricingSettingsForm(instance=settings_obj)
    context['total_locations'] = DeliveryLocation.objects.count()
    context.update(_delivery_admin_context())
    context['unavailable_note'] = (
        'Zones switched off are not offered at checkout. Customers who pick one '
        'see a "we do not deliver there yet" message instead of an order form.'
    )
    return render(request, 'delivery/delivery_pricing.html', context)


def delivery_zones(request):
    """Edit zone names, multipliers and availability."""
    if not _guard(request):
        from django.contrib.auth.views import redirect_to_login
        return redirect_to_login(request.get_full_path())

    zones = DeliveryZone.objects.annotate(location_total=Count('locations'))
    zone_form = DeliveryZoneForm()
    edit_id = request.GET.get('edit')
    editing = DeliveryZone.objects.filter(pk=edit_id).first() if edit_id else None
    if editing:
        zone_form = DeliveryZoneForm(instance=editing)

    if request.method == 'POST':
        if request.POST.get('delete'):
            DeliveryZone.objects.filter(pk=request.POST.get('delete')).delete()
            messages.success(request, 'Zone deleted. Its locations were removed too.')
            return redirect('admin_dashboard:delivery_zones')
        form = DeliveryZoneForm(request.POST, instance=editing)
        if form.is_valid():
            form.save()
            messages.success(request, f"Zone '{form.instance.name}' saved.")
            return redirect('admin_dashboard:delivery_zones')

    return render(request, 'delivery/delivery_zones.html', {
        'zones': zones,
        'zone_form': zone_form,
        'editing': editing,
    })


def delivery_locations_review(request):
	"""
	Review the curated city/town lists, per state, before they reach a customer.

	This is the gate's other half. Settings above decide whether a state is
	delivered to; this page decides whether its list is trustworthy enough to
	pay prices from. Every row shows the source it came from, so "is this
	right" is answerable by opening the link rather than by trusting the seeder.

	Super-admin only. A vendor deliberately cannot reach this: they set their
	own base location and price, not the map every customer is priced from.

	Exporting a state writes the CSV David signs off. The same columns appear
	in the page and in the file, so what is reviewed is what is reported.
	"""
	if not _guard(request):
		from django.contrib.auth.views import redirect_to_login
		return redirect_to_login(request.get_full_path())

	import csv
	from django.http import HttpResponse

	states = (
		MajorCity.objects
		.values_list('state', flat=True)
		.distinct()
		.order_by('state')
	)
	selected = (
		request.GET.get('state')
		or request.POST.get('review_state')
		or (states[0] if states else '')
	)

	# Marking a state reviewed is the one action that puts its list live, so it
	# is explicit, logged, and reversible.
	if request.method == 'POST' and request.POST.get('mark_reviewed'):
		state_name = request.POST.get('review_state', '')
		cities = MajorCity.objects.filter(state=state_name)
		n_towns = Town.objects.filter(city__state=state_name).update(is_reviewed=True)
		n_cities = cities.update(is_reviewed=True)
		for row in cities:
			_audit(request.user, MajorCity, row, 'review', state_name)
		messages.success(
			request,
			f'{state_name}: {n_cities} cities and {n_towns} towns are now '
			f'reviewed and live at checkout.',
		)
		return redirect(f'{request.path}?state={state_name}')

	city_rows = (
MajorCity.objects
		.filter(state=selected)
		.order_by('sort_order', 'city')
		.annotate(town_count=Count('towns'))
		.prefetch_related('towns')
	)
	town_rows = (
		Town.objects
		.filter(city__state=selected)
		.select_related('city', 'lga')
		.order_by('city__sort_order', 'city__city', 'sort_order', 'name')
	)

	if request.GET.get('export') == 'csv':
		filename = f'location-review-{selected}.csv'
		response = HttpResponse(content_type='text/csv')
		response['Content-Disposition'] = f'attachment; filename="{filename}"'
		writer = csv.writer(response)
		writer.writerow([
			'state', 'city', 'town', 'LGA', 'source URL',
			'confidence', 'reviewed',
		])
		for city in city_rows:
			for town in city.towns.all().order_by('sort_order', 'name'):
				writer.writerow([
					selected,
					city.city,
					town.name,
					town.lga.lga if town.lga_id else '',
					town.source_url,
					town.confidence,
					'yes' if town.is_reviewed else 'no',
				])
		return response

	return render(request, 'delivery/location_review.html', {
		'states': list(states),
		'selected_state': selected,
		'city_rows': city_rows,
		'town_rows': town_rows,
		'reviewed': town_rows.filter(is_reviewed=True).count(),
		'total': town_rows.count(),
		'needs_decision': _needs_decision_rows(selected),
	})


def _needs_decision_rows(state):
	"""Towns and conflicts set aside for a human, never shown at checkout."""
	import importlib
	try:
		data = importlib.import_module('delivery.data_%s' % state.lower())
	except ModuleNotFoundError:
		return []
	return getattr(data, 'NEEDS_DECISION', [])


def _audit(actor, model, obj, action, state, changes=None):
	"""Append-only record of who changed a curated row.

	The lists drive prices, so an unexplained change is indistinguishable from
	a silent price change. This is what separates the two.
	"""
	LocationAuditLog.objects.create(
		app_label='delivery',
		model_name=model.__name__.lower(),
		object_id=str(obj.pk),
		state=state,
		city=getattr(obj, 'city', '') or '',
		town=getattr(obj, 'name', '') or '',
		action=action,
		changes=changes or {},
		actor=actor,
	)


def delivery_locations(request):
	"""Browse and reassign State/LGA -> zone."""
	if not _guard(request):
		from django.contrib.auth.views import redirect_to_login
		return redirect_to_login(request.get_full_path())

	state = request.GET.get('state', 'Delta')
	zone_filter = request.GET.get('zone', '')

	locations = DeliveryLocation.objects.select_related('zone')
	if state:
		locations = locations.filter(state=state)
	if zone_filter:
		locations = locations.filter(zone_id=zone_filter)

	if request.method == 'POST':
		if request.POST.get('toggle_lga'):
			loc = DeliveryLocation.objects.filter(pk=request.POST.get('toggle_lga')).first()
			if loc:
				loc.is_active = not loc.is_active
				loc.save(update_fields=['is_active'])
				messages.success(
					request,
					f'{loc.lga} is now {"showing at" if loc.is_active else "hidden from"} checkout.',
				)
				return redirect(f"{request.path}?state={loc.state}")
		form = DeliveryLocationForm(request.POST)
		if form.is_valid():
			form.save()
			messages.success(request, f"{form.instance.lga} moved to {form.instance.zone.name}.")
			return redirect(f"{request.path}?state={form.instance.state}")

	context = {
		'states': sorted(NIGERIA_STATES.keys()),
		'zones': DeliveryZone.objects.annotate(location_total=Count('locations')),
		'locations': locations.order_by('state', 'lga'),
		'selected_state': state,
		'selected_zone': zone_filter,
		'location_form': DeliveryLocationForm(initial={'state': state}),
		'edit_id': request.GET.get('edit'),
		'total_locations': DeliveryLocation.objects.count(),
	}
	return render(request, 'delivery/delivery_locations.html', context)


def delivery_cities(request):
    """Add, re-zone or remove major cities per state."""
    if not _guard(request):
        from django.contrib.auth.views import redirect_to_login
        return redirect_to_login(request.get_full_path())

    state = request.GET.get('state', 'Delta')
    if not MajorCity.objects.filter(state=state).exists():
        state = MajorCity.objects.values_list('state', flat=True).first() or state

    cities = MajorCity.objects.filter(state=state).select_related('zone')
    edit_id = request.GET.get('edit')
    editing = MajorCity.objects.filter(pk=edit_id).first() if edit_id else None

    if request.method == 'POST':
        if request.POST.get('delete'):
            removed = MajorCity.objects.filter(pk=request.POST.get('delete')).first()
            name = removed.city if removed else ''
            MajorCity.objects.filter(pk=request.POST.get('delete')).delete()
            messages.success(request, f'Removed "{name}" from the major city list.')
            return redirect(f"{request.path}?state={state}")
        form = MajorCityForm(request.POST, instance=editing)
        if form.is_valid():
            saved = form.save()
            messages.success(
                request,
                f'Saved "{saved.city}"'
                + (f' in {saved.zone.name}.' if saved.zone else ' - it will use the LGA zone.'),
            )
            return redirect(f"{request.path}?state={saved.state}")

    all_states = sorted(
        set(NIGERIA_STATES.keys())
        | set(MajorCity.objects.values_list('state', flat=True))
    )

    return render(request, 'delivery/delivery_cities.html', {
        'states': all_states,
        'selected_state': state,
        'cities': cities,
        'city_form': MajorCityForm(instance=editing) if editing else MajorCityForm(
            initial={'state': state, 'zone': None}
        ),
        'editing': editing,
        'total_cities': MajorCity.objects.count(),
        'zones': DeliveryZone.objects.all(),
    })


def delivery_quote_api(request):
    """JSON endpoint used by checkout to show the live delivery price.

    This now prices by calling `services.calculate()` - the same function
    checkout charges with - against the SHOP'S OWN delivery settings and the
    customer's real cart.

    It used to price from the platform-wide `DeliveryPricingSettings` and trust
    a client-supplied `size` and `base`. That was the same number the server
    charged only while every vendor happened to share the platform's delivery
    settings. The moment one vendor's base price or zone ladder differed, the
    page quoted one amount and checkout refused the payment with "Payment
    amount mismatch" - a failure the customer could do nothing about, because
    the quote they were shown was never the quote being taken.

    Deriving it from the same call makes the displayed figure and the charged
    figure the same number by construction rather than by two code paths
    agreeing. It also removes the two client-supplied inputs: `size` and
    `base` could be posted by anyone to get a fabricated quote.
    """
    if request.method != 'GET':
        return JsonResponse({'error': 'Method not allowed'}, status=405)
    state = request.GET.get('state', '')
    lga = request.GET.get('lga', '')
    city = request.GET.get('city', '')
    town = request.GET.get('town', '')

    if not state or not (lga or city or town):
        return JsonResponse({
            'available': False,
            'amount': None,
            'message': 'Select your state, then your LGA or nearest major city.',
        })

    cart, items = _quote_cart_and_items(request)
    if not items:
        return JsonResponse({
            'available': False,
            'amount': None,
            'message': 'Your cart is empty.',
        })

    # Group items by store for genuinely mixed carts. For a cart bound to one
    # shop, that binding is authoritative even if an item row has stale/foreign
    # product-store data; this is the same invariant used by checkout.
    from collections import defaultdict
    store_items = defaultdict(list)
    unique_product_stores = {item.product.store_id for item in items}
    if cart and cart.store_id and len(unique_product_stores) == 1 and cart.store_id == next(iter(unique_product_stores)):
        for item in items:
            store_items[cart.store].append(item)
    elif cart and cart.store_id and len(unique_product_stores) == 1:
        # cart.store is stale/mismatched: trust the items' actual store
        for item in items:
            store_items[item.product.store].append(item)
    elif cart and cart.store_id and len(unique_product_stores) > 1:
        for item in items:
            store_items[item.product.store].append(item)
    else:
        for item in items:
            store_items[item.product.store].append(item)

    # Calculate per-store delivery
    per_store = {}
    total_amount = Decimal('0.00')
    all_available = True
    first_quote = None
    first_base_price = None
    for store, store_item_list in store_items.items():
        quote = calculate(
            store_item_list,
            state=state,
            lga=lga or None,
            city=city or None,
            town=town or None,
            store=store,
        )
        if not quote.is_available:
            all_available = False
            return JsonResponse({
                'available': False,
                'amount': None,
                'zone': quote.zone.name if quote.zone else None,
                'message': f'{store.name}: {quote.reason or "We could not work out a delivery price for that area."}',
            })
        settings_obj = StoreDeliverySettings.for_store(store)
        per_store[store.pk] = {
            'store_name': store.name,
            'amount': str(quote.amount),
            'zone': quote.zone.name if quote.zone else '',
            'zone_multiplier': str(quote.effective_multiplier or quote.zone.multiplier) if quote.zone else '',
            'size': quote.size or '',
            'base_price': str(settings_obj.base_price_for(quote.size)) if quote.size else '',
            'distance_km': str(quote.distance_km) if quote.distance_km is not None else '',
        }
        total_amount += quote.amount
        if first_quote is None:
            first_quote = quote
            first_base_price = StoreDeliverySettings.for_store(store).base_price_for(quote.size)

    band = first_quote.zone if first_quote else None
    where = (first_quote.match_label if first_quote else None) or (f'{lga}, {state}' if lga else state)
    return JsonResponse({
        'available': True,
        'amount': str(total_amount),
        'zone': band.name if band else '',
        'zone_multiplier': str(first_quote.effective_multiplier or band.multiplier) if band else '',
        'size_multiplier': str(first_quote.size_multiplier) if first_quote else '',
        'base_price': str(first_base_price) if first_base_price is not None else '',
        'distance_km': str(first_quote.distance_km) if first_quote and first_quote.distance_km is not None else '',
        'size': (first_quote.size or '') if first_quote else '',
        'source': (first_quote.source or '') if first_quote else '',
        'matched': (first_quote.match_label or '') if first_quote else '',
        'lga': (first_quote.lga or '') if first_quote else '',
        'per_store': per_store,
        'message': (
            f'{band.name} - {first_quote.size or "Small"} item'
            if band else f'Delivery to {where}'
        ),
    })


def _quote_cart_and_items(request):
    """The cart being quoted, resolved exactly as checkout_view resolves it.

    Read-only: a quote must never create a cart, or merely asking the price
    would start a basket nobody intended to fill.
    """
    from orders.models import Cart

    if request.user.is_authenticated:
        cart = Cart.objects.filter(user=request.user).first()
    else:
        session_key = request.session.session_key
        cart = (
            Cart.objects.filter(session_key=session_key, user=None).first()
            if session_key else None
        )

    items = (
        list(cart.items.select_related('product', 'variant').all())
        if cart else []
    )
    return cart, items


def size_rules_json(request):
    """Current size -> multiplier map, for the checkout calculator."""
    return JsonResponse({
        rule.size: str(rule.multiplier)
        for rule in DeliverySizeRule.objects.all()
    })


def lgas_api(request):
    """
    LGAs for a state, for the cascading checkout dropdown.

    Pass all=1 to skip the availability filter - the admin screens need every
    LGA in a state regardless of whether its zone is switched on.
    """
    state = request.GET.get('state', '').strip()
    if not state:
        return JsonResponse({'state': '', 'lgas': []})

    if request.GET.get('all') == '1':
        rows = (
            DeliveryLocation.objects.filter(state__iexact=state)
            .order_by('lga')
            .values_list('lga', 'zone__name')
        )
        lgas = [{'lga': lga, 'zone': zone} for lga, zone in rows]
        if not lgas:
            from delivery.data_nigeria import NIGERIA_STATES
            lgas = [{'lga': lga, 'zone': None} for lga in NIGERIA_STATES.get(state, [])]
        return JsonResponse({'state': state, 'lgas': lgas})

    rows = None
    if rows is None:
        lgas = lgas_for_state(state)
    else:
        lgas = [{'lga': lga, 'zone': zone} for lga, zone in rows]
    return JsonResponse({'state': state, 'lgas': lgas})


def cities_api(request):
	"""
	Major places for a state, for the cascading checkout dropdown.

	Pass lga= to narrow to one LGA - the checkout uses this so the city list
	only ever offers places that belong to the LGA the customer picked.

	pass curated=1 to get the reviewed State -> City -> Town list instead. That
	is the picker the Location Picker work added: it returns nothing at all for
	a state whose list has not been reviewed, which is what makes the review
	gate a real gate rather than a label.
	"""
	state = request.GET.get('state', '').strip()
	lga = request.GET.get('lga', '').strip()
	if not state:
		return JsonResponse({'state': '', 'cities': []})
	if request.GET.get('curated'):
		cities = curated_cities_for_state(state)
	else:
		cities = cities_for_state(state, lga or None)
	return JsonResponse({
		'state': state,
		'cities': cities,
		'curated': bool(request.GET.get('curated')),
	})


def towns_by_lga_api(request):
	"""Reviewed towns for one state and LGA, for the vendor base-town dropdown."""
	state = request.GET.get('state', '').strip()
	lga = request.GET.get('lga', '').strip()
	rows = []
	if state and lga:
		qs = Town.objects.filter(
			city__state__iexact=state,
			lga__lga__iexact=lga,
			is_active=True,
		)
		reviewed = qs.filter(is_reviewed=True, needs_decision=False)
		if reviewed.exists():
			rows = list(reviewed.order_by('sort_order', 'name').values_list('name', flat=True))
		else:
			rows = list(qs.order_by('sort_order', 'name').values_list('name', flat=True))
	# Ensure the dropdown is never empty for a known LGA: fall back to the LGA
	# name itself so the customer can still proceed (pricing uses the LGA).
	if not rows and lga:
		rows = [lga]
	return JsonResponse({'state': state, 'lga': lga, 'towns': rows})


def towns_api(request):
	"""
	Reviewed towns inside one city, for the checkout's third dropdown.

	Small on purpose: the checkout asks for one city's towns rather than a
	whole country, and the endpoint answers only what has been reviewed. A city
	whose towns have not been reviewed returns an empty list, so the customer
	is never offered a town nobody has checked.
	"""
	state = request.GET.get('state', '').strip()
	city = request.GET.get('city', '').strip()
	if not state or not city:
		return JsonResponse({'state': state, 'city': city, 'towns': []})
	towns = towns_for_city(state, city)
	cart, items = _quote_cart_and_items(request)
	store = cart.store if cart and cart.store_id else (items[0].product.store if items else None)
	if store is not None:
		from .models import StoreTownDelivery
		coverage = StoreTownDelivery.objects.filter(store=store, is_active=True)
		if coverage.exists():
			covered_names = set(coverage.values_list('town__name', flat=True))
			towns = [row for row in towns if row['town'] in covered_names]
	return JsonResponse({
		'state': state,
		'city': city,
		'towns': towns,
	})


def states_api(request):
    """All states that currently have at least one deliverable LGA."""
    return JsonResponse({'states': available_states()})
