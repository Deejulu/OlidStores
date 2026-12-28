"""
Views for the "Delivery & Locations" block that lives inside Content
Management -> Checkout.

Kept in the delivery app but routed through the admin dashboard so the section
sits with the rest of Content Management, where the owner expects to find it.
"""
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.shortcuts import redirect, render

from .data_nigeria import NIGERIA_STATES
from .distance import base_location_label, reassign_bands_from_base, resolve_base_coordinates
from .models import (
    DeliveryLocation,
    DeliveryPricingSettings,
    DeliveryState,
    DeliveryZone,
    StoreDeliveryBand,
    StoreDeliverySettings,
    StoreDeliveryState,
    StoreTownDelivery,
    Town,
)


def _guard(request):
    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated:
        return False
    if getattr(user, 'is_superuser', False):
        return True
    return getattr(user, 'role', None) == 'admin'


def cms_delivery_settings(request):
    """
    Save the base location, base price, rounding and which states are live.

    This is the Content Management side of delivery pricing. Changing the base
    location optionally recalculates every auto-zoned location's distance and
    band, so the owner sees the effect straight away.
    """
    if not _guard(request):
        from django.contrib.auth.views import redirect_to_login
        return redirect_to_login(request.get_full_path())

    # This screen edits the platform's own shop. Vendor-facing delivery
    # settings are added with the vendor dashboard; until then the default
    # shop is the only shop that can be configured.
    settings_obj = StoreDeliverySettings.for_store(None)
    recalc = False

    from django.utils.http import url_has_allowed_host_and_scheme

    def _safe_next():
        next_url = (request.POST.get('next') or '').strip()
        if next_url and url_has_allowed_host_and_scheme(
            url=next_url,
            allowed_hosts={request.get_host()},
            require_https=request.is_secure(),
        ):
            return next_url
        return 'admin_dashboard:content_manage'

    if request.method == 'POST':
        if 'save_delivery_states' in request.POST:
            wanted = set(request.POST.getlist('delivery_states'))
            StoreDeliveryState.objects.filter(store=settings_obj.store).delete()
            for state_name in wanted:
                if DeliveryState.objects.filter(name__iexact=state_name, is_active=True).exists():
                    StoreDeliveryState.objects.create(
                        store=settings_obj.store,
                        name=state_name,
                        is_active=True,
                    )
            messages.success(request, 'Saved. Your additional delivery states are updated.')
            return redirect(_safe_next())

        if 'save_delivery_towns' in request.POST:
            coverage_states = set(
                StoreDeliveryState.objects.filter(
                    store=settings_obj.store, is_active=True,
                ).values_list('name', flat=True)
            )
            coverage_states.add(settings_obj.base_state)

            wanted_ids = set(request.POST.getlist('delivery_towns'))
            allowed = Town.objects.filter(
                pk__in=wanted_ids,
                city__state__in=coverage_states,
                is_active=True,
                is_reviewed=True,
                needs_decision=False,
            )

            selected_states = {
                name.strip().lower()
                for name in allowed.values_list('city__state', flat=True)
            }
            missing_states = sorted(
                name for name in coverage_states
                if name.strip().lower() != (settings_obj.base_state or '').strip().lower()
                and name.strip().lower() not in selected_states
            )
            if missing_states:
                messages.error(
                    request,
                    'Choose at least one town or LGA in each additional state before saving: '
                    f'{", ".join(missing_states)}.',
                )
                return redirect(_safe_next())

            StoreTownDelivery.objects.filter(store=settings_obj.store).delete()
            StoreTownDelivery.objects.bulk_create([
                StoreTownDelivery(store=settings_obj.store, town=town, is_active=True)
                for town in allowed
            ])
            messages.success(request, 'Saved. Your covered towns are updated.')
            return redirect(_safe_next())

        base_state = (request.POST.get('base_state') or '').strip()
        base_lga = (request.POST.get('base_lga') or '').strip()
        base_city = (request.POST.get('base_city') or '').strip()
        try:
            base_price = Decimal(request.POST.get('base_price') or '0')
        except (InvalidOperation, TypeError):
            base_price = settings_obj.base_price
        try:
            rounding = Decimal(request.POST.get('rounding_step') or '50')
        except (InvalidOperation, TypeError):
            rounding = settings_obj.rounding_step

        moved = (
            base_state != settings_obj.base_state
            or base_lga != settings_obj.base_lga
        )

        if not base_state or not base_lga:
            messages.error(request, 'Choose both a base state and a base LGA.')
        elif not DeliveryLocation.objects.filter(
            state__iexact=base_state, lga__iexact=base_lga
        ).exists():
            messages.error(
                request,
                f'"{base_lga}" is not a known LGA in {base_state}.',
            )
        elif base_city and not Town.objects.filter(
            city__state__iexact=base_state,
            lga__lga__iexact=base_lga,
            name__iexact=base_city,
            is_active=True,
            is_reviewed=True,
            needs_decision=False,
        ).exists():
            messages.error(
                request,
                f'"{base_city}" is not a reviewed town in {base_lga}, {base_state}.',
            )
        else:
            settings_obj.base_state = base_state
            settings_obj.base_lga = base_lga
            settings_obj.base_city = base_city
            settings_obj.base_price = base_price
            settings_obj.rounding_step = rounding
            # Force the coordinates to be re-read from the new base LGA.
            settings_obj.base_latitude = None
            settings_obj.base_longitude = None
            settings_obj.save()
            recalc = moved or 'recalculate' in request.POST

            wanted = set(request.POST.getlist('active_states'))
            for row in DeliveryState.objects.all():
                row.is_active = row.name in wanted
                row.save(update_fields=['is_active'])

            if recalc:
                summary = reassign_bands_from_base(settings_obj.store)
                if not summary['ok']:
                    messages.warning(
                        request,
                        f'Settings saved, but zones were not recalculated: {summary.get("error", "")}',
                    )
                else:
                    messages.success(
                        request,
                        f'Saved. {summary["processed"]} locations recalculated from '
                        f'{base_location_label()} ({summary["skipped_manual"]} kept your '
                        'manual zone).',
                    )
            else:
                active = DeliveryState.objects.filter(is_active=True).count()
                messages.success(
                    request,
                    f'Saved. {active} state{"s" if active != 1 else ""} now showing at checkout.',
                )
            return redirect(_safe_next())

    states = sorted(NIGERIA_STATES.keys())
    active = set(
        DeliveryState.objects.filter(is_active=True).values_list('name', flat=True)
    )
    lgas = list(
        DeliveryLocation.objects.filter(
            state__iexact=settings_obj.base_state
        ).order_by('lga').values_list('lga', flat=True)
    )
    cities = list(
        Town.objects.filter(
            city__state__iexact=settings_obj.base_state,
            lga__lga__iexact=settings_obj.base_lga,
            is_active=True,
            is_reviewed=True,
            needs_decision=False,
        ).order_by('sort_order', 'name').values_list('name', flat=True)
    )

    # Extra states the shop delivers to (in addition to base state).
    cms_delivery_states = set(
        StoreDeliveryState.objects.filter(
            store=settings_obj.store, is_active=True
        ).values_list('name', flat=True)
    )
    coverage_states = set(cms_delivery_states)
    coverage_states.add(settings_obj.base_state)

    # Towns grouped by state then LGA, for the "Towns you deliver to" section.
    cms_towns = list(
        Town.objects.filter(
            city__state__in=coverage_states,
            is_active=True,
            is_reviewed=True,
            needs_decision=False,
        ).select_related('city', 'lga').order_by(
            'city__state', 'lga__lga', 'city__sort_order', 'sort_order', 'name'
        )
    )
    cms_town_groups = []
    base_lga_lower = (settings_obj.base_lga or '').lower()
    for state_name in sorted(coverage_states, key=lambda value: value.lower()):
        state_lgas = []
        state_towns = [town for town in cms_towns if town.city.state == state_name]
        for town in state_towns:
            lga_name = town.lga.lga
            group = next((item for item in state_lgas if item['lga'] == lga_name), None)
            if group is None:
                group = {
                    'lga': lga_name,
                    'towns': [],
                    'is_base_lga': lga_name.lower() == base_lga_lower,
                }
                state_lgas.append(group)
            group['towns'].append(town)
        cms_town_groups.append({
            'state': state_name,
            'is_base': state_name.lower() == (settings_obj.base_state or '').lower(),
            'lgas': state_lgas,
        })

    cms_covered_towns = set(
        StoreTownDelivery.objects.filter(
            store=settings_obj.store, is_active=True,
        ).values_list('town_id', flat=True)
    )
    if settings_obj.base_state and settings_obj.base_lga and settings_obj.base_city:
        base_town = Town.objects.filter(
            city__state__iexact=settings_obj.base_state,
            lga__lga__iexact=settings_obj.base_lga,
            name__iexact=settings_obj.base_city,
            is_active=True,
        ).first()
        if base_town:
            cms_covered_towns.add(base_town.pk)

    return render(request, 'delivery/_cms_checkout_block.html', {
        'delivery_settings': settings_obj,
        'base_label': base_location_label(settings_obj),
        'cms_states': states,
        'cms_active_states': active,
        'cms_delivery_states': cms_delivery_states,
        'cms_towns': cms_towns,
        'cms_town_groups': cms_town_groups,
        'cms_covered_towns': cms_covered_towns,
        'cms_base_lgas': lgas,
        'cms_base_cities': cities,
        'zones': StoreDeliveryBand.objects.filter(store=settings_obj.store),
        'base_coords': resolve_base_coordinates(settings_obj),
    })
