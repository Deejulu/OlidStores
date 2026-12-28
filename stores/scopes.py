"""Vendor-side store scoping.

Scoping here is EXPLICIT AND OPT-IN, never ambient. There are exactly five
deliberately cross-store surfaces (see scoping_lint/checks.py):

  1. the shop directory          4. platform chat
  2. the customer account area   5. the platform catalog
  3. Super Admin oversight

Everything else must be scoped. Two attributes are used and they mean different
things, which is the whole point of keeping them separate:

  request.store  WHO YOU MAY MANAGE. Set only by @vendor_scope, from the signed
                 in user's StoreMembership. Never from a URL parameter, a POST
                 field or a query string. Absence means "no vendor access".
  request.shop   WHICH SHOP A CUSTOMER IS BROWSING. Set by the public storefront
                 views from the URL slug. Says nothing about authorisation.

Getting these two backwards is how a cross-vendor leak happens, so they are
named differently, set in different places, and used for different purposes.
"""

from functools import wraps

from django.conf import settings
from django.db import models
from django.http import Http404
from django.shortcuts import redirect

from .models import StoreMembership, StoreMembershipRole


class VendorScopeError(Http404):
	"""The caller has no membership on the requested store.

	Deliberately a 404 and not a 403: a 403 confirms the object exists, and
	"that shop exists but is not yours" is itself information about another
	vendor.
	"""


class VendorModeOff(Http404):
	"""The multi-vendor surfaces are switched off.

	The tenant layer ships dark. With VENDOR_MODE off, every vendor dashboard,
	admin oversight and catalog page answers 404, so the site behaves exactly as
	it did before the store foreign keys existed and a half-configured shop can
	never be reached by a customer.
	"""


def vendor_mode_enabled():
	"""Whether the vendor-facing surfaces are switched on at all.

	Read through django.conf.settings on every call rather than captured at
	import, so a test using override_settings takes effect immediately.
	"""
	return bool(getattr(settings, 'VENDOR_MODE', False))


def vendor_store_for(user, store_id=None):
	"""The one store a user may manage.

	Returns None when the user has no membership at all, or when they have
	memberships but the request named a store they do not belong to. Callers get
	None rather than an exception so a superuser path can be handled separately.
	"""
	if not user or not user.is_authenticated:
		return None
	# When a chooser selection is present, resolve that exact membership. If no
	# selection was supplied, default to the first shop the vendor joined.
	memberships = StoreMembership.objects.filter(user=user).select_related('store')
	if store_id is not None:
		membership = memberships.filter(store_id=store_id).first()
	else:
		membership = memberships.order_by('pk').first()
	if membership is None:
		return None
	return membership.store


def vendor_scope(*, role=None, allow_superuser=False, store_slug_kwarg=None, fallback='deny'):
	"""Resolve the caller's store from their membership and expose it.

	role, when given, additionally requires the membership to hold it. Only
	'owner' exists in v1 but the check is written against the role set so
	manager and staff can be added without touching call sites.

	store_slug_kwarg names a URL kwarg holding the shop slug. For an ordinary
	vendor it is only ever checked against their own membership, so naming
	someone else's shop still fails. It exists so a superuser can reach a named
	shop, which is an explicit admin path rather than a silent fallback to "no
	store" - an absent request.store must never be readable as "no restriction".

	fallback='deny' raises, which is correct for anything that changes data.
	fallback='redirect' sends an unauthenticated caller to the login page.
	"""
	def decorator(view_func):
		@wraps(view_func)
		def wrapper(request, *args, **kwargs):
			# Checked before anything else: with the flag off the surface does not
			# exist, and 404 is what a page that was never shipped should say.
			if not vendor_mode_enabled():
				raise VendorModeOff('Vendor features are not enabled.')

			from .models import Store
			store_id = kwargs.get('store_id')
			slug = kwargs.get(store_slug_kwarg) if store_slug_kwarg else None

			# Persist the vendor's chosen shop across navigation. A multi-store
			# vendor who picks a shop (via ?store=<id> or the chooser) keeps it
			# selected on every subsequent vendor page, even when a link omits
			# the param. Without this, content management and its sub-pages
			# silently fell back to the vendor's first shop.
			if store_id is None and slug is None:
				try:
					store_id = request.session.get('vendor_store_id')
				except Exception:
					store_id = None

			named = None
			if store_id is not None:
				named = Store.objects.filter(pk=store_id).first()
			elif slug is not None:
				named = Store.objects.filter(slug=slug).first()

			if named is None:
				named = vendor_store_for(request.user)

			if named is not None:
				membership_store = vendor_store_for(request.user, store_id=named.pk)
				if membership_store is not None:
					# A real member of the named shop (supports multi-store owners).
					store = membership_store
				elif request.user.is_authenticated and request.user.is_superuser and allow_superuser:
					store = named
				else:
					raise VendorScopeError('No vendor access to this store.')
			else:
				raise VendorScopeError('No vendor access to this store.')

			request.store = store
			try:
				request.session['vendor_store_id'] = store.pk
			except Exception:
				pass
			if role is not None:
				membership = StoreMembership.objects.filter(
					user=request.user, store=store,
				).first()
				if membership is None or not _role_permits(membership.role, role):
					raise VendorScopeError('Insufficient role for this store.')

			return view_func(request, *args, **kwargs)
		return wrapper
	return decorator


def _role_permits(held, required):
	"""Whether a held role satisfies a required role.

	Owner satisfies everything. The remaining roles are placeholders in v1, so
	this is written once here rather than duplicated per call site.
	"""
	if held == StoreMembershipRole.OWNER:
		return True
	return held == required


class StoreScopedQuerySet(models.QuerySet):
	"""A queryset that can be pinned to one store.

	Attached to the model's DEFAULT manager rather than added as a second one.
	A second manager built from this class starts from an empty queryset, which
	silently drops the default manager's filters - notably Order's
	is_deleted=False - and would resurrect soft-deleted orders in a vendor
	dashboard. Deriving the default manager from this queryset keeps every
	existing filter and only adds ``for_store``.
	"""

	def for_store(self, store):
		if store is None:
			raise ValueError(
				'for_store(None) would remove the scoping entirely. Resolve the '
				'shop first, or use an explicitly cross-store surface.'
			)
		return self.filter(store=store)


# Derived with from_queryset, NOT as_manager(): as_manager() returns an
# INSTANCE, which cannot be subclassed, and ActiveOrderManager needs to extend
# this while keeping its own get_queryset.
#
#   objects = StoreScopedManager()                     # base case
#   class ActiveOrderManager(StoreScopedManager): ...  # keeping its filters
StoreScopedManager = models.Manager.from_queryset(StoreScopedQuerySet)


class StoreScopedMixin:
	"""View mixin for vendor dashboards.

	``request.store`` must already be set by @vendor_scope. This only asserts
	that, so a view cannot accidentally read an absent store as "no store".
	"""

	def get_store(self):
		store = getattr(self.request, 'store', None)
		if store is None:
			raise VendorScopeError(
				'View uses StoreScopedMixin without @vendor_scope. '
				'Decide deliberately whether it is a cross-store surface.'
			)
		return store
