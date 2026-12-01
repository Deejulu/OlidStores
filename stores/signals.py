from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from .models import Store


@receiver(post_save, sender=Store)
@receiver(post_delete, sender=Store)
def invalidate_directory_cache_on_store_change(sender, instance, **kwargs):
	"""The published directory is cached under one global key.

	Invalidating from the model layer rather than the admin views means a store
	becoming active, suspended or opting out of the directory takes effect
	immediately, whichever screen made the change.
	"""
	from .directory_views import invalidate_directory_cache

	invalidate_directory_cache()