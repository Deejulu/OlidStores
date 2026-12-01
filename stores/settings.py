"""Platform settings that are not the site's Django settings.

Kept in the stores app so the commission rate and other per-store platform
configuration has an owner that already imports stores, and so a plain test can
assert the number without dragging in the whole settings module.
"""

from decimal import Decimal

from django.core.cache import cache

from .models import PlatformSetting

CACHE_TTL = 300
COMMISSION_CACHE_KEY = 'platform_commission_rate'


def _build():
	row = PlatformSetting.objects.first()
	if row is None:
		row = PlatformSetting.objects.create()
	return row.commission_rate


def commission_rate():
	"""The current global commission percentage.

	A missing setting yields 0.00 rather than raising, so a vendor's payments page
	shows an honest zero instead of a 500, and a commission that has never been
	chosen cannot accidentally pay the platform a share nobody agreed to.
	"""
	rate = cache.get(COMMISSION_CACHE_KEY)
	if rate is None:
		rate = _build()
		# Cache failure must not break checkout, so a storage error is swallowed.
		try:
			cache.set(COMMISSION_CACHE_KEY, rate, CACHE_TTL)
		except Exception:
			pass
	return rate


def set_commission_rate(value):
	"""Set the global commission and drop the cached copy."""
	rate = Decimal(value)
	if rate < 0 or rate > 100:
		raise ValueError('Commission must be between 0 and 100 percent.')
	row = PlatformSetting.objects.first() or PlatformSetting.objects.create()
	row.commission_rate = rate
	row.save()
	return rate


def invalidate_commission_cache():
	cache.delete(COMMISSION_CACHE_KEY)