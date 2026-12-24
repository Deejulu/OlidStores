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
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from stores.onboarding_views import VENDOR_TERMS_VERSION, VendorApplicationForm, _add_form_validation_errors
from stores.onboarding_views import VENDOR_TERMS_VERSION, VendorApplicationForm, _add_form_validation_errors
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


@_no_cache
def signup_existing(request):
    if not vendor_mode_enabled():
        raise Http404('Vendor features are not enabled.')

    step = request.POST.get('step') or request.GET.get('step') or 'creds'

    # If already authenticated (e.g. session restored), go to the form.
    if request.user.is_authenticated and step != 'creds':
        return _render_form(request, request.user)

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
            return _render_form(request, user)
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
        return _render_form(request, user)

    # step == 'form'
    if not request.user.is_authenticated:
        return redirect('users:signup_existing')
    return _render_form(request, request.user)


def _render_form(request, user):
    existing = Store.objects.filter(owner=user).order_by('-created_at').first()
    form = VendorApplicationForm(request.POST or None, instance=Store())
    prefill_base_state = prefill_base_lga = prefill_base_city = prefill_base_price = prefill_base_price_medium = prefill_base_price_large = ''
    if request.method == 'POST':
        action = request.POST.get('action', 'submit')
        if form.is_valid():
            if action == 'submit':
                try:
                    form.validate_for_submission()
                except Exception as exc:
                    _add_form_validation_errors(form, exc)
            if not form.errors:
                store = form.save(commit=False)
                store.owner = user
                store.social_links = form.cleaned_data['social_links_text']
                store.status = StoreStatus.SUBMITTED if action == 'submit' else StoreStatus.DRAFT
                if action == 'submit':
                    store.terms_version_accepted = VENDOR_TERMS_VERSION
                    store.terms_accepted_at = timezone.now()
                store.save()
                ensure_owner_membership(store)
                from delivery.models import StoreDeliverySettings
                ds = StoreDeliverySettings.for_store(store, _skip_recalc=True)
                ds.base_state = request.POST.get('base_state', '').strip()
                ds.base_lga = request.POST.get('base_lga', '').strip()
                ds.base_city = (request.POST.get('base_city') or '').strip()
                try:
                    ds.base_price = Decimal(request.POST.get('base_price') or '0')
                except Exception:
                    ds.base_price = Decimal('0')
                try:
                    ds.base_price_medium = Decimal(request.POST.get('base_price_medium') or '0')
                except Exception:
                    ds.base_price_medium = Decimal('0')
                try:
                    ds.base_price_large = Decimal(request.POST.get('base_price_large') or '0')
                except Exception:
                    ds.base_price_large = Decimal('0')
                ds.save()
                from delivery.distance import reassign_bands_from_base
                reassign_bands_from_base(store)
                if action == 'submit':
                    messages.success(
                        request,
                        f'Congratulations! Your new shop "{store.name}" is linked to your '
                        f'existing account and submitted for review.',
                    )
                else:
                    messages.success(request, 'New shop draft saved and linked to your account.')
                return redirect('stores_vendor:home')
    else:
        if existing:
            # Pre-fill everything the user shouldn't have to re-enter, but leave
            # the shop name and about blank for them to write. Delivery base
            # (state/LGA/price) is carried over from the existing shop too.
            form.initial.update({
                'name': '',
                'tagline': existing.tagline or '',
                'about': '',
                'contact_email': existing.contact_email or user.email or '',
                'contact_phone': existing.contact_phone or user.phone or '',
                'bank_name': existing.bank_name or '',
                'bank_code': existing.bank_code or '',
                'account_number': existing.account_number or '',
                'account_holder_name': existing.account_holder_name or '',
                'social_links_text': ', '.join(
                    f'{net}={url}' for net, url in (existing.social_links or {}).items()
                ),
            })
            prefill_base_state = ''
            prefill_base_lga = ''
            prefill_base_price = ''
            try:
                from delivery.models import StoreDeliverySettings
                ds = StoreDeliverySettings.objects.filter(store=existing).first()
                if ds:
                    prefill_base_state = ds.base_state or ''
                    prefill_base_lga = ds.base_lga or ''
                    prefill_base_city = ds.base_city or ''
                    prefill_base_price = ds.base_price or ''
                    prefill_base_price_medium = ds.base_price_medium or ''
                    prefill_base_price_large = ds.base_price_large or ''
            except Exception:
                pass
        else:
            prefill_base_state = prefill_base_lga = ''
            prefill_base_price = ''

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

    return render(request, 'users/signup_existing.html', {
        'step': 'form',
        'form': form,
        'user': user,
        'existing': existing,
        'terms_version': VENDOR_TERMS_VERSION,
        'banks': banks or [],
        'selected_bank_code': '',
        'delivery_ready': delivery_ready,
        'delivery_missing': delivery_missing,
        'prefill_base_state': prefill_base_state,
        'prefill_base_lga': prefill_base_lga,
        'prefill_base_city': prefill_base_city,
        'prefill_base_price': prefill_base_price,
        'prefill_base_price_medium': prefill_base_price_medium,
        'prefill_base_price_large': prefill_base_price_large,
    })