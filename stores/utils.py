"""Helpers for resolving the platform's own store.

The default store owns the entire existing catalogue. It exists so the
migration and the test fixtures both have one obvious place to get a Store
from, rather than each growing their own lookup.
"""

from django.contrib.auth import get_user_model
from django.db import transaction

DEFAULT_STORE_SLUG = 'olid-stores'
DEFAULT_STORE_NAME = 'Olid Stores'
SYSTEM_USERNAME = 'platform-system'


def get_default_store():
	"""Return the platform store, creating it on first use.

	Falls back to a system user when the database has no superuser yet, which
	is the case in a freshly migrated test database.
	"""
	from .models import Store, StoreMembership, StoreMembershipRole, StoreStatus

	store = Store.objects.filter(slug=DEFAULT_STORE_SLUG).first()
	if store is not None:
		return store

	with transaction.atomic():
		store = Store.objects.filter(slug=DEFAULT_STORE_SLUG).first()
		if store is not None:
			return store

		User = get_user_model()
		owner = User.objects.filter(is_superuser=True).order_by('pk').first()
		if owner is None:
			owner, _ = User.objects.get_or_create(
				username=SYSTEM_USERNAME,
				defaults={'email': 'system@localhost', 'is_staff': True},
			)

		store = Store.objects.create(
			name=DEFAULT_STORE_NAME,
			slug=DEFAULT_STORE_SLUG,
			owner=owner,
			status=StoreStatus.ACTIVE,
			is_listed_in_directory=True,
		)
		StoreMembership.objects.get_or_create(
			user=owner,
			store=store,
			defaults={'role': StoreMembershipRole.OWNER},
		)
		return store
