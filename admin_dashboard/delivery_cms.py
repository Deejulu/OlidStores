"""
Context for the "Delivery & Locations" block embedded in Content Management.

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
    MajorCity,
    StoreDeliveryBand,
    StoreDeliverySettings,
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
        MajorCity.objects.filter(state__iexact=settings_obj.base_state)
        .order_by('city')
        .values_list('city', flat=True)
    )

    context.update({
        'delivery_settings': settings_obj,
        'base_label': base_location_label(settings_obj),
        'cms_states': states,
        'cms_active_states': active,
        'cms_base_lgas': lgas,
        'cms_base_cities': cities,
        'zones': StoreDeliveryBand.objects.filter(store=settings_obj.store),
        'base_coords': resolve_base_coordinates(settings_obj),
    })
    return context
