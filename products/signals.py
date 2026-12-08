from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver
from .models import Category, Product
from users.models_notification import Notification
from django.contrib.auth import get_user_model

@receiver(post_save, sender=Product)
def notify_new_product(sender, instance, created, **kwargs):
    if created:
        User = get_user_model()
        users = User.objects.filter(is_active=True)
        for user in users:
            Notification.objects.create(
                user=user,
                store=instance.store,
                title="New Product Added!",
                message=f"Check out our new product: {instance.name}",
                is_important=True
            )

def _invalidate_category_caches(store_id):
	"""Drop the cached category lists that render in shared page chrome.

	Invalidation lives here rather than in the admin views because the footer
	and search dropdown are cached per shop, and any code path that changes a
	category or product has to invalidate it. The per-shop cache keys are only
	reachable from the model layer, not from whichever view happened to save.
	"""
	from .context_processors import invalidate_category_caches

	invalidate_category_caches(store_id)

@receiver(post_save, sender=Category)
@receiver(post_delete, sender=Category)
def invalidate_on_category_change(sender, instance, **kwargs):
	_invalidate_category_caches(instance.store_id)

@receiver(post_save, sender=Product)
@receiver(post_delete, sender=Product)
def invalidate_on_product_change(sender, instance, **kwargs):
	_invalidate_category_caches(instance.store_id)
