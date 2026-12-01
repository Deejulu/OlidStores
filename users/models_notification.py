from django.db import models
from django.conf import settings

class Notification(models.Model):
    """
    Notification system for both customers and admin users.
    Supports different notification types with links to related objects.
    """
    # Notification Types
    TYPE_GENERAL = 'general'
    TYPE_ORDER = 'order'
    TYPE_CHAT = 'chat'
    TYPE_PRODUCT = 'product'
    TYPE_PROMOTION = 'promotion'
    TYPE_VENDOR = 'vendor'
    
    TYPE_CHOICES = [
        (TYPE_GENERAL, 'General'),
        (TYPE_ORDER, 'Order'),
        (TYPE_CHAT, 'Chat'),
        (TYPE_PRODUCT, 'Product'),
        (TYPE_PROMOTION, 'Promotion'),
        (TYPE_VENDOR, 'Vendor'),
    ]
    
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, 
        on_delete=models.CASCADE, 
        null=True, 
        blank=True, 
        help_text="Leave blank to send to all users"
    )
    store = models.ForeignKey(
        'stores.Store', null=True, blank=True,
        on_delete=models.SET_NULL, related_name='notifications',
        help_text="Scopes this notification to a specific vendor's shop"
    )
    notification_type = models.CharField(
        max_length=20, 
        choices=TYPE_CHOICES, 
        default=TYPE_GENERAL,
        db_index=True
    )
    title = models.CharField(max_length=200)
    message = models.TextField()
    
    # Related objects for context
    order_id = models.PositiveIntegerField(null=True, blank=True, help_text="Related order ID")
    conversation_id = models.PositiveIntegerField(null=True, blank=True, help_text="Related chat conversation ID")
    product_id = models.PositiveIntegerField(null=True, blank=True, help_text="Related product ID")
    
    # Action URL for quick navigation
    action_url = models.CharField(max_length=500, blank=True, help_text="URL to navigate when notification is clicked")
    
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    is_read = models.BooleanField(default=False, db_index=True)
    is_important = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=['user', '-created_at']),
            models.Index(fields=['user', 'is_read']),
            models.Index(fields=['store', '-created_at']),
            models.Index(fields=['store', 'is_read']),
        ]

    def __str__(self):
        user_display = 'All' if self.user is None else self.user.username
        return f"{self.get_notification_type_display()}: {self.title} ({user_display})"
    
    def mark_as_read(self):
        """Mark this notification as read."""
        if not self.is_read:
            self.is_read = True
            self.save(update_fields=['is_read'])


class NotificationPreference(models.Model):
    """
    Per-user preference for which notification types are delivered.

    Each row is a per-user opt-in/opt-out for one notification type. A user
    who only wants order notifications can switch off chat and payouts by
    creating a row with enabled=False for those types. No row means the
    global default (enabled).
    """

    NOTIFICATION_PREFERENCE_TYPES = [
        ('order', 'Order notifications'),
        ('chat', 'Chat message notifications'),
        ('vendor', 'Payout notifications'),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='notification_preferences',
    )
    notification_type = models.CharField(
        max_length=20,
        choices=NOTIFICATION_PREFERENCE_TYPES,
        db_index=True,
    )
    enabled = models.BooleanField(default=True, help_text='False means the user has explicitly opted out of this type.')

    class Meta:
        indexes = [
            models.Index(fields=['user', 'notification_type']),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=('user', 'notification_type'),
                name='unique_notification_preference_per_user_type',
            ),
        ]

    def __str__(self):
        return f"{self.user} - {self.notification_type} - {'on' if self.enabled else 'off'}"
