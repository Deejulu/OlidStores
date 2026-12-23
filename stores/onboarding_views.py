"""Vendor application and payout-correction screens.

Applicants use these owner-bound screens before they have a StoreMembership.
They do not receive vendor-dashboard access until payout activation succeeds.
"""

from pathlib import Path
from urllib.parse import urlsplit

from django import forms
from django.contrib import messages
from django.contrib.auth.views import redirect_to_login
from django.http import FileResponse, Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from paystack import activation
from paystack.client import PaystackClient
from paystack.errors import PaystackError

from .models import Store, StoreStatus, StoreStatusEvent
from .payouts import (
	PayoutSetupError,
	ensure_split_group,
	ensure_owner_membership,
	ensure_subaccount,
	split_enabled,
)
from .scopes import vendor_mode_enabled
from .settings import commission_rate

VENDOR_TERMS_VERSION = '1.0'


class VendorApplicationForm(forms.ModelForm):
	terms_accepted = forms.BooleanField(
		required=False,
		label='I have read and agree to the Vendor Terms of Service, version 1.0.',
	)
	social_links_text = forms.CharField(
		required=False,
		label='Social links',
		help_text='Enter comma-separated links such as instagram=https://example.com/shop.',
	)

	class Meta:
		model = Store
		fields = (
			'name', 'tagline', 'about', 'contact_email', 'contact_phone',
			'bank_name', 'bank_code', 'account_number', 'account_holder_name',
		)

	def __init__(self, *args, **kwargs):
		super().__init__(*args, **kwargs)
		self.fields['social_links_text'].initial = ', '.join(
			f'{network}={url}'
			for network, url in (self.instance.social_links or {}).items()
		)
		for field in self.fields.values():
			field.widget.attrs.setdefault('class', 'form-control')
		self.fields['terms_accepted'].widget.attrs['class'] = 'form-check-input'

	def clean_social_links_text(self):
		raw = self.cleaned_data.get('social_links_text', '')
		links = {}
		for entry in raw.split(','):
			entry = entry.strip()
			if not entry:
				continue
			if '=' not in entry:
				raise forms.ValidationError(
					'Use network=https://address for each social link.'
				)
			network, url = (part.strip() for part in entry.split('=', 1))
			parsed = urlsplit(url)
			if not network or parsed.scheme not in ('http', 'https') or not parsed.netloc:
				raise forms.ValidationError(
					'Social links must use a network name and an http or https URL.'
				)
			links[network[:40]] = url
		return links

	def validate_for_submission(self):
		errors = self._payout_detail_errors()
		if not self.cleaned_data.get('terms_accepted'):
			errors['terms_accepted'] = (
				'You must accept the vendor terms before submitting.'
			)
		# Delivery settings must be configured before submission.
		store = self.instance
		if store and store.pk:
			try:
				ds = store.delivery_settings
				if not (ds and ds.base_state and ds.base_lga):
					errors['delivery'] = (
						'Configure your delivery base location (state, LGA and '
						'base price) before submitting your application.'
					)
			except Exception:
				errors['delivery'] = (
					'Configure your delivery settings before submitting your application.'
				)
		if errors:
			raise forms.ValidationError(errors)

	def validate_payout_details(self):
		errors = self._payout_detail_errors()
		if errors:
			raise forms.ValidationError(errors)

	def _payout_detail_errors(self):
		errors = {}
		for field in (
			'contact_email', 'contact_phone', 'bank_name', 'bank_code',
			'account_number', 'account_holder_name',
		):
			if not self.cleaned_data.get(field):
				errors[field] = 'This is required before you can submit your application.'
		return errors


def _add_form_validation_errors(form, exc):
	if hasattr(exc, 'error_dict'):
		for field, errors in exc.error_dict.items():
			target = field if field in form.fields else None
			for error in errors:
				form.add_error(target, error)
	else:
		form.add_error(None, exc)


def vendor_application(request):
	if not vendor_mode_enabled():
		raise Http404('Vendor features are not enabled.')
	if not request.user.is_authenticated:
		return redirect_to_login(
			request.get_full_path(),
			login_url=reverse('users:login'),
		)

	store = (
		Store.objects
		.filter(owner=request.user)
		.order_by('-created_at')
		.first()
	)
	if store and store.status in (StoreStatus.ACTIVE, StoreStatus.SUSPENDED):
		return redirect('stores_vendor:home')

	if store and store.status == StoreStatus.VERIFICATION_FAILED:
		return _correct_payout_details(request, store)

	if store and store.status != StoreStatus.DRAFT:
		return render(request, 'stores/vendor/application_status.html', {
			'store': store,
			'terms_version': VENDOR_TERMS_VERSION,
		})

	initial = {}
	if store is None:
		initial = {
			'contact_email': request.user.email,
			'contact_phone': getattr(request.user, 'phone', '') or '',
		}
	form = VendorApplicationForm(
		request.POST or None,
		instance=store,
		initial=initial,
	)
	action = request.POST.get('action', 'submit') if request.method == 'POST' else ''

	if request.method == 'POST' and form.is_valid():
		if action == 'submit':
			try:
				form.validate_for_submission()
			except forms.ValidationError as exc:
				_add_form_validation_errors(form, exc)
		elif action != 'save_draft':
			form.add_error(None, 'Choose whether to save a draft or submit the application.')

		if not form.errors:
			store = form.save(commit=False)
			store.owner = request.user
			store.social_links = form.cleaned_data['social_links_text']
			if not store.pk:
				store.status = StoreStatus.DRAFT
			if action == 'submit':
				previous = store.status
				store.status = StoreStatus.SUBMITTED
				store.terms_version_accepted = VENDOR_TERMS_VERSION
				store.terms_accepted_at = timezone.now()
			store.save()
			if action == 'submit':
				StoreStatusEvent.objects.create(
					store=store,
					from_status=previous,
					to_status=StoreStatus.SUBMITTED,
					actor=request.user,
					note=f'Application submitted with vendor terms {VENDOR_TERMS_VERSION}.',
				)
				messages.success(request, 'Your shop application has been submitted for review.')
			else:
				messages.success(request, 'Your application draft has been saved.')
			return redirect('stores_vendor:application')

	from .utils import get_default_store

	# Cached bank list for the searchable dropdown.
	from django.core.cache import cache
	banks = cache.get('paystack_banks_nigeria')
	if banks is None:
		try:
			from paystack.client import PaystackClient
			from django.conf import settings as _s
			client = PaystackClient(secret_key=_s.PAYSTACK_SECRET)
			banks = client.list_banks(country='nigeria', currency='NGN')
			cache.set('paystack_banks_nigeria', banks, 86400)
		except Exception:
			banks = []

	delivery_ready = False
	delivery_missing = []
	if store and store.pk:
		try:
			from delivery.models import StoreDeliverySettings
			ds = StoreDeliverySettings.objects.filter(store=store).first()
			if not ds or not (ds.base_state or '').strip() or not (ds.base_lga or '').strip():
				delivery_missing.append('Base location (state and LGA)')
			if not ds or not ds.base_price or ds.base_price <= 0:
				delivery_missing.append('Base delivery price')
			delivery_ready = len(delivery_missing) == 0
		except Exception:
			delivery_ready = False
			delivery_missing = ['Delivery settings']

	context = {
		'form': form,
		'store': store,
		'terms_version': VENDOR_TERMS_VERSION,
		'can_submit': True,
		'banks': banks or [],
		'selected_bank_code': (store.bank_code if store else ''),
		'delivery_ready': delivery_ready,
		'delivery_missing': delivery_missing,
	}
	return render(request, 'stores/vendor/application_form.html', context)


def vendor_add_shop(request):
	"""Add an additional shop under the logged-in vendor's existing account.

	This is the "I already have a shop, create another" path. The user stays the
	same (same username/email/phone); only a NEW Store is created, with a fresh
	form (not pre-filled from the existing shop). The account number is checked
	so a different owner can't reuse an in-use account, but the same owner may
	use the same or a different account for their new shop.
	"""
	if not vendor_mode_enabled():
		raise Http404('Vendor features are not enabled.')
	if not request.user.is_authenticated:
		return redirect_to_login(request.get_full_path(), login_url=reverse('users:login'))

	store = Store()  # brand-new, unsaved shop
	form = VendorApplicationForm(request.POST or None, instance=store)
	action = request.POST.get('action', 'submit') if request.method == 'POST' else ''

	if request.method == 'POST' and form.is_valid():
		if action == 'submit':
			try:
				form.validate_for_submission()
			except forms.ValidationError as exc:
				_add_form_validation_errors(form, exc)
		elif action != 'save_draft':
			form.add_error(None, 'Choose whether to save a draft or submit the application.')

		if not form.errors:
			store = form.save(commit=False)
			store.owner = request.user
			store.social_links = form.cleaned_data['social_links_text']
			if not store.pk:
				store.status = StoreStatus.DRAFT
			if action == 'submit':
				previous = store.status  # DRAFT for a brand-new shop
				store.status = StoreStatus.SUBMITTED
				store.terms_version_accepted = VENDOR_TERMS_VERSION
				store.terms_accepted_at = timezone.now()
			store.save()
			ensure_owner_membership(store)
			from delivery.models import StoreDeliverySettings
			# Delivery details are set by the vendor on the delivery page; create
			# the settings record now (empty base) so it exists and can be edited.
			ds = StoreDeliverySettings.for_store(store, _skip_recalc=True)
			ds.save()
			if action == 'submit':
				StoreStatusEvent.objects.create(
					store=store,
					from_status=previous,
					to_status=StoreStatus.SUBMITTED,
					actor=request.user,
					note=f'Additional shop application submitted with vendor terms {VENDOR_TERMS_VERSION}.',
				)
				messages.success(request, 'Your new shop application has been submitted for review.')
			else:
				messages.success(request, 'Your new shop draft has been saved.')
			return redirect('stores_vendor:application')

	# Cached bank list for the searchable dropdown (same as the first-shop form).
	from django.core.cache import cache
	banks = cache.get('paystack_banks_nigeria')
	if banks is None:
		try:
			from paystack.client import PaystackClient
			from django.conf import settings as _s
			client = PaystackClient(secret_key=_s.PAYSTACK_SECRET)
			banks = client.list_banks(country='nigeria', currency='NGN')
			cache.set('paystack_banks_nigeria', banks, 86400)
		except Exception:
			banks = []

	delivery_ready = False
	delivery_missing = []
	if store.pk:
		try:
			from delivery.models import StoreDeliverySettings
			ds = StoreDeliverySettings.objects.filter(store=store).first()
			if not ds or not (ds.base_state or '').strip() or not (ds.base_lga or '').strip():
				delivery_missing.append('Base location (state and LGA)')
			if not ds or not ds.base_price or ds.base_price <= 0:
				delivery_missing.append('Base delivery price')
			delivery_ready = len(delivery_missing) == 0
		except Exception:
			delivery_ready = False
			delivery_missing = ['Delivery settings']

	context = {
		'form': form,
		'store': store,
		'terms_version': VENDOR_TERMS_VERSION,
		'can_submit': True,
		'banks': banks or [],
		'selected_bank_code': store.bank_code,
		'delivery_ready': delivery_ready,
		'delivery_missing': delivery_missing,
		'is_add_shop': True,
	}
	return render(request, 'stores/vendor/application_form.html', context)


def _correct_payout_details(request, store):
	form = VendorApplicationForm(request.POST or None, instance=store)
	if request.method == 'POST' and form.is_valid():
		action = request.POST.get('action')
		if action == 'save_draft':
			store = form.save(commit=False)
			store.social_links = form.cleaned_data['social_links_text']
			store.payout_verified_at = None
			store.save()
			messages.success(request, 'Your corrected payout details have been saved.')
			return redirect('stores_vendor:application')
		if action != 'retry_payout':
			form.add_error(None, 'Choose whether to save details or retry payout verification.')
		elif not split_enabled():
			form.add_error(
				None,
				'Payout retries are currently disabled while the platform completes payment verification.',
			)
		else:
			try:
				form.validate_payout_details()
			except forms.ValidationError as exc:
				_add_form_validation_errors(form, exc)

			if not form.errors:
				store = form.save(commit=False)
				store.social_links = form.cleaned_data['social_links_text']
				store.payout_verified_at = None
				store.save()
				previous = store.status
				pending = activation.transition(
					store.status,
					activation.Event.RESUBMIT,
					activation.TransitionContext(
						actor=activation.Actor.VENDOR,
						bank_details_supplied=True,
					),
				)
				store.status = pending.next_status.value
				store.save(update_fields=['status', 'updated_at'])
				StoreStatusEvent.objects.create(
					store=store,
					from_status=previous,
					to_status=store.status,
					actor=request.user,
					note='Vendor corrected payout details and requested verification again.',
				)
				try:
					client = PaystackClient()
					if store.paystack_subaccount_code:
						client.update_subaccount(
							store.paystack_subaccount_code,
							settlement_bank=store.bank_code,
							account_number=store.account_number,
							business_name=store.name,
						)
					else:
						ensure_subaccount(store, client=client)

					verification = client.verify_settlement_account(
						business_name=store.name,
						settlement_bank=store.bank_code,
						account_number=store.account_number,
						percentage_charge=commission_rate(),
						subaccount_code=store.paystack_subaccount_code,
					)
					if not verification.ok:
						raise PayoutSetupError(verification.reason)
					store.payout_verified_at = timezone.now()
					store.payout_verification_error = ''
					store.save(update_fields=[
						'payout_verified_at', 'payout_verification_error', 'updated_at',
					])
					ensure_split_group(store, client=client)
				except PaystackError as exc:
					verification_error = str(exc)
				except PayoutSetupError as exc:
					verification_error = exc.message
				else:
					verification_error = ''

				if verification_error:
					failed = activation.transition(
						store.status,
						activation.Event.PAYOUT_SETUP_FAILED,
						activation.TransitionContext(
							actor=activation.Actor.PAYSTACK,
							reason=verification_error,
						),
					)
					previous = store.status
					store.status = failed.next_status.value
					store.payout_verification_error = verification_error
					store.payout_verified_at = None
					store.save(update_fields=[
						'status', 'payout_verification_error', 'payout_verified_at',
						'updated_at',
					])
					StoreStatusEvent.objects.create(
						store=store,
						from_status=previous,
						to_status=store.status,
						actor=None,
						note=f'Payout verification failed: {verification_error}',
					)
					messages.error(request, f'Payout verification failed: {verification_error}')
					return redirect('stores_vendor:application')

				activated = activation.transition(
					store.status,
					activation.Event.PAYOUT_SETUP_SUCCEEDED,
					activation.TransitionContext(
						actor=activation.Actor.PAYSTACK,
						payout_account_verified=True,
					),
				)
				previous = store.status
				store.status = activated.next_status.value
				store.payout_verification_error = ''
				store.save(update_fields=[
					'status', 'payout_verification_error', 'updated_at',
				])
				StoreStatusEvent.objects.create(
					store=store,
					from_status=previous,
					to_status=store.status,
					note='Paystack verified corrected payout details; shop activated.',
				)
				ensure_owner_membership(store)
				messages.success(request, 'Payout details verified. Your vendor dashboard is now available.')
				return redirect('stores_vendor:home')

	return render(request, 'stores/vendor/application_form.html', {
		'form': form,
		'store': store,
		'terms_version': VENDOR_TERMS_VERSION,
		'can_submit': False,
		'payout_retry': True,
		'payout_error': store.payout_verification_error,
		'payout_retries_enabled': split_enabled(),
	})


def vendor_terms(request):
	if not vendor_mode_enabled():
		raise Http404('Vendor features are not enabled.')
	if not request.user.is_authenticated:
		return redirect_to_login(
			request.get_full_path(),
			login_url=reverse('users:login'),
		)
	terms_path = (
		Path(__file__).resolve().parent.parent
		/ 'docs' / 'legal' / 'VENDOR_TERMS_OF_SERVICE.md'
	)
	try:
		terms_file = terms_path.open('rb')
	except OSError as exc:
		raise Http404('Vendor terms are unavailable.') from exc
	return FileResponse(
		terms_file,
		as_attachment=True,
		filename=f'vendor-terms-v{VENDOR_TERMS_VERSION}.md',
		content_type='text/markdown',
	)
