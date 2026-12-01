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
    MajorCity,
    StoreDeliveryBand,
    StoreDeliverySettings,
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

    if request.method == 'POST':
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
            return redirect(request.POST.get('next') or 'admin_dashboard:content_manage')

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
        MajorCity.objects.filter(
            state__iexact=settings_obj.base_state
        ).order_by('city').values_list('city', flat=True)
    )

    return render(request, 'delivery/_cms_checkout_block.html', {
        'delivery_settings': settings_obj,
        'base_label': base_location_label(settings_obj),
        'cms_states': states,
        'cms_active_states': active,
        'cms_base_lgas': lgas,
        'cms_base_cities': cities,
        'zones': StoreDeliveryBand.objects.filter(store=settings_obj.store),
        'base_coords': resolve_base_coordinates(settings_obj),
    })
