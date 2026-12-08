"""
Context for the "Delivery & Locations" block that lives inside Content
Management -> Checkout.

Import kept here rather than in the delivery app so admin_dashboard does not
need to know how delivery pricing is shaped, and the delivery app does not
need to know how Content Management renders.
"""
from delivery.data_nigeria import NIGERIA_STATES
from delivery.distance import base_location_label, resolve_base_coordinates
from delivery.models import (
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


def _delivery_cms_context(context):
    # The platform's own shop. Vendor delivery settings arrive with the vendor
    # dashboard; until then this block only configures the default shop.
    settings_obj = StoreDeliverySettings.for_store(None)

    states = sorted(NIGERIA_STATES.keys())
    active = set(
        DeliveryState.objects.filter(is_active=True).values_list('name', flat=True)
    )
    lgas = list(
        DeliveryLocation.objects.filter(state__iexact=settings_obj.base_state)
        .order_by('lga')
        .values_list('lga', flat=True)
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

    context.update({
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
    return context
