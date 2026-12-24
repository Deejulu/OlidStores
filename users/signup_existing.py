"""Existing-vendor signup flow: prove ownership of an existing account (login +
three security questions), then create a NEW shop under that same account,
prefilled with the existing shop's details so the vendor mainly changes the name.

This is a signup pattern (not a post-login menu). Steps held in the session:
  creds   -> enter existing account identifier + password
  questions -> answer the three stored security questions
  form    -> new-shop form (prefilled from the existing shop), then submit
"""

from decimal import Decimal

import functools

from django.contrib import messages
from django.contrib.auth import authenticate, login
from django.contrib.auth.hashers import check_password
from django.http import Http404
from django.db import transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from stores.onboarding_views import VENDOR_TERMS_VERSION
from stores.payouts import ensure_owner_membership
from stores.models import Store, StoreStatus
from users.models import SecurityQuestion
from stores.scopes import vendor_mode_enabled


def _find_account(identifier):
    from .models import CustomUser

    identifier = (identifier or '').strip()
    if not identifier:
        return None
    for label in ('username__iexact', 'email__iexact', 'phone__iexact'):
        user = CustomUser.objects.filter(**{label: identifier}).first()
        if user:
            return user
    return None


def _security_questions(user):
    return list(
        user.security_answers.select_related('question').order_by('question_id')
    )


def _verify_answers(user, answers):
        """Verify the provided answers against the account's stored hashes.

        Returns True when every provided answer matches. An account with no
        stored answers has nothing to check here; the caller treats that as
        'nothing to verify' and relies on the password proof instead.
        """
        stored = {sa.question_id: sa.answer_hash for sa in user.security_answers.all()}
        if not answers:
            return not stored  # nothing provided and nothing stored -> ok
        for question_id, answer in answers.items():
            expected = stored.get(int(question_id))
            if not answer or expected is None:
                return False
            if not check_password(answer.strip().lower(), expected):
                return False
        return True


def _no_cache(view):
    @functools.wraps(view)
    def wrapper(request, *args, **kwargs):
        response = view(request, *args, **kwargs)
        if hasattr(response, 'headers'):
            response['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
            response['Pragma'] = 'no-cache'
        return response
    return wrapper


EXISTING_VENDOR_VERIFICATION_TTL = 10 * 60


def _mark_existing_vendor_verified(request, user):
    request.session['existing_vendor_verified_user_id'] = user.pk
    request.session['existing_vendor_verified_at'] = timezone.now().timestamp()


def _has_fresh_existing_vendor_verification(request, user):
    verified_user_id = request.session.get('existing_vendor_verified_user_id')
    verified_at = request.session.get('existing_vendor_verified_at')
    if verified_user_id != user.pk or not verified_at:
        return False
    try:
        expired = timezone.now().timestamp() - float(verified_at) > EXISTING_VENDOR_VERIFICATION_TTL
    except (TypeError, ValueError):
        expired = True
    if expired:
        request.session.pop('existing_vendor_verified_user_id', None)
        request.session.pop('existing_vendor_verified_at', None)
        return False
    return True


@_no_cache
def signup_existing(request):
    if not vendor_mode_enabled():
        raise Http404('Vendor features are not enabled.')

    step = request.POST.get('step') or request.GET.get('step') or 'creds'

    # An authenticated browser still needs a fresh password/security-question
    # proof before it can reuse account credentials for another shop.
    if request.user.is_authenticated and step != 'creds':
        if _has_fresh_existing_vendor_verification(request, request.user):
            return _render_form(request, request.user)
        return render(request, 'users/signup_existing.html', {'step': 'creds'})

    if request.method == 'GET' or step == 'creds':
        return render(request, 'users/signup_existing.html', {'step': 'creds'})

    if step == 'verify':
        identifier = request.POST.get('identifier', '')
        password = request.POST.get('password', '')
        user = _find_account(identifier)
        if user is None or authenticate(request, username=user.username, password=password) is None:
            messages.error(request, 'Those login details are not correct.')
            return render(request, 'users/signup_existing.html', {'step': 'creds'})
        questions = _security_questions(user)
        if not questions:
            # No security answers on file: the password is the proof, so go
            # straight to the new-shop form instead of blocking.
            request.session['existing_verify_user_id'] = user.pk
            login(request, user, backend='django.contrib.auth.backends.ModelBackend')
            _mark_existing_vendor_verified(request, user)
            return redirect(f"{reverse('users:signup_existing')}?step=form")
        request.session['existing_verify_user_id'] = user.pk
        return render(request, 'users/signup_existing.html', {
            'step': 'questions',
            'questions': [(sq.question_id, sq.question.question_text) for sq in questions],
        })

    if step == 'answers':
        user_id = request.session.get('existing_verify_user_id')
        if not user_id:
            return redirect('users:signup_existing')
        from .models import CustomUser
        user = CustomUser.objects.filter(pk=user_id).first()
        if user is None:
            request.session.pop('existing_verify_user_id', None)
            return redirect('users:signup_existing')
        stored_questions = _security_questions(user)
        answers, ok = {}, True
        for idx, sq in enumerate(stored_questions, start=1):
            qid = request.POST.get(f'question_{idx}')
            ans = request.POST.get(f'answer_{idx}', '')
            if not qid or not ans:
                ok = False
                break
            if int(qid) != sq.question_id:
                ok = False
                break
            answers[sq.question_id] = ans
        if not ok or not _verify_answers(user, answers):
            messages.error(request, 'Some security answers do not match. Please try again.')
            return render(request, 'users/signup_existing.html', {
                'step': 'questions',
                'questions': [(sq.question_id, sq.question.question_text) for sq in stored_questions],
            })
        request.session.pop('existing_verify_user_id', None)
        login(request, user, backend='django.contrib.auth.backends.ModelBackend')
        _mark_existing_vendor_verified(request, user)
        return redirect(f"{reverse('users:signup_existing')}?step=form")

    # step == 'form'
    if not request.user.is_authenticated:
        return redirect('users:signup_existing')
    return _render_form(request, request.user)


def _render_form(request, user):
    from users.forms import VendorShopForm
    from users.views_verification import _parse_social_links

    # Owner is the canonical link, but older/sample shops may only have the
    # membership populated. Fall back to the OWNER membership so the new-shop
    # form still pre-fills for those accounts instead of appearing blank.
    existing = Store.objects.filter(owner=user).order_by('-created_at').first()
    if existing is None:
        from stores.models import StoreMembership, StoreMembershipRole
        existing = (
            Store.objects.filter(
                memberships__user=user,
                memberships__role=StoreMembershipRole.OWNER,
            )
            .distinct()
            .order_by('-created_at')
            .first()
        )
    form = VendorShopForm(request.POST or None)
    if request.method == 'POST':
        action = request.POST.get('action', 'submit')
        if form.is_valid():
            if not form.errors:
                data = form.cleaned_data
                with transaction.atomic():
                    store = Store(
                        name=(data.get('vendor_shop_name') or '').strip() or f"{user.first_name} {user.last_name}",
                        owner=user,
                        # Adding another shop always starts a fresh draft. The
                        # vendor must complete that shop's delivery settings
                        # and submit it through the normal review workflow.
                        status=StoreStatus.DRAFT,
                        contact_email=(data.get('vendor_email') or '').strip(),
                        contact_phone=(data.get('vendor_phone') or '').strip(),
                        bank_name=(data.get('bank_name') or '').strip(),
                        bank_code=(data.get('bank_code') or '').strip(),
                        account_number=(data.get('account_number') or '').strip(),
                        account_holder_name=(data.get('account_holder_name') or '').strip(),
                    )
                    social_raw = (data.get('vendor_social') or '').strip()
                    store.social_links = _parse_social_links(social_raw) if social_raw else {}
                    store.save()
                    ensure_owner_membership(store)
                    from delivery.models import StoreDeliverySettings
                    ds = StoreDeliverySettings.for_store(store, _skip_recalc=True)
                    ds.base_state = (data.get('base_state') or '').strip()
                    ds.base_lga = (data.get('base_lga') or '').strip()
                    ds.base_city = (data.get('base_city') or '').strip()
                    ds.base_price = data.get('base_price') or Decimal('0')
                    ds.base_price_medium = data.get('base_price_medium')
                    ds.base_price_large = data.get('base_price_large')
                    ds.save()
                    from delivery.distance import reassign_bands_from_base
                    reassign_bands_from_base(store)
                messages.success(
                    request,
                    f'Your new shop "{store.name}" was created as a draft and linked to your '
                    'account. Complete its delivery settings, then submit it for review from '
                    'the shop dashboard.',
                )
                # If the vendor now has more than one shop (e.g. the existing
                # one plus the new one), send them to the shop chooser so
                # they can pick which shop to work in.
                from stores.models import StoreMembership
                request.session.pop('existing_vendor_verified_user_id', None)
                request.session.pop('existing_vendor_verified_at', None)
                if StoreMembership.objects.filter(user=user).count() > 1:
                    return redirect('stores_vendor:chooser')
                return redirect('stores_vendor:home')
    else:
        if existing:
            form.initial.update({
                # Require a deliberate new shop identity. Other details are
                # copied for convenience, but the new shop name must be entered
                # instead of silently reusing the old name.
                'vendor_shop_name': '',
                'vendor_email': existing.contact_email or '',
                'vendor_phone': existing.contact_phone or '',
                'vendor_social': '\n'.join((existing.social_links or {}).values()),
                'bank_name': existing.bank_name or '',
                'bank_code': existing.bank_code or '',
                'account_number': existing.account_number or '',
                'account_holder_name': existing.account_holder_name or '',
            })
            try:
                from delivery.models import StoreDeliverySettings
                ds = StoreDeliverySettings.objects.filter(store=existing).first()
                if ds:
                    form.initial['base_state'] = ds.base_state or ''
                    form.initial['base_lga'] = ds.base_lga or ''
                    form.initial['base_city'] = ds.base_city or ''
                    form.initial['base_price'] = ds.base_price
                    form.initial['base_price_medium'] = ds.base_price_medium
                    form.initial['base_price_large'] = ds.base_price_large
            except Exception:
                pass

            # The form was created before these initial values were known, so
            # rebuild the dependent choices for the first render. Without this
            # the saved LGA/town exists in initial data but is not an option in
            # the select element.
            from delivery.data_nigeria import NIGERIA_STATES
            selected_state = form.initial.get('base_state') or ''
            selected_lga = form.initial.get('base_lga') or ''
            form.fields['base_lga'].choices = [('', 'Select L.G.A.')] + [
                (lga, lga) for lga in sorted(NIGERIA_STATES.get(selected_state, {}))
            ]
            town_choices = [('', 'Select town (optional)')]
            if selected_state and selected_lga:
                from delivery.models import Town
                town_choices += [
                    (name, name) for name in Town.objects.filter(
                        city__state__iexact=selected_state,
                        lga__lga__iexact=selected_lga,
                        is_active=True,
                        is_reviewed=True,
                        needs_decision=False,
                    ).order_by('sort_order', 'name').values_list('name', flat=True)
                ]
            form.fields['base_city'].choices = town_choices

    from django.core.cache import cache
    from paystack.client import PaystackClient
    from django.conf import settings as _s
    banks = cache.get('paystack_banks_nigeria')
    if banks is None:
        try:
            client = PaystackClient(secret_key=_s.PAYSTACK_SECRET)
            banks = client.list_banks(country='nigeria', currency='NGN')
            cache.set('paystack_banks_nigeria', banks, 86400)
        except Exception:
            banks = []

    delivery_ready = False
    delivery_missing = []
    if existing:
        try:
            from delivery.models import StoreDeliverySettings
            ds = StoreDeliverySettings.objects.filter(store=existing).first()
            if ds and (ds.base_state or '').strip() and (ds.base_lga or '').strip() and ds.base_price:
                delivery_ready = True
            else:
                delivery_missing.append('Base location and delivery price')
        except Exception:
            delivery_missing.append('Delivery settings')

    import json
    from delivery.data_nigeria import NIGERIA_STATES
    return render(request, 'users/signup_existing.html', {
        'step': 'form',
        'form': form,
        'user': user,
        'existing': existing,
        'terms_version': VENDOR_TERMS_VERSION,
        'banks': banks or [],
        'selected_bank_code': (existing.bank_code if existing else '') or '',
        'delivery_ready': delivery_ready,
        'delivery_missing': delivery_missing,
        'delivery_lgas_json': json.dumps({s: sorted(lgas) for s, lgas in NIGERIA_STATES.items()}),
    })
