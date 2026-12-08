"""
Signals for core app - handles notifications for chat messages
"""
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.contrib.auth import get_user_model
from django.urls import reverse
from .models import ChatMessage
from users.models_notification import Notification

User = get_user_model()


@receiver(post_save, sender=ChatMessage)
def notify_chat_message(sender, instance, created, **kwargs):
    """
    Send notifications when chat messages are created:
    - Notify admin when customer sends a message
    - Notify vendor when customer messages their store
    - Notify customer when admin or vendor replies
    """
    if not created:
        return

    conversation = instance.conversation

    if instance.sender_type == 'customer':
        admin_users = User.objects.filter(
            models.Q(role='admin') | models.Q(is_superuser=True),
            is_active=True
        ).distinct()

        for admin in admin_users:
            Notification.objects.create(
                user=admin,
                store=conversation.store,
                notification_type=Notification.TYPE_CHAT,
                title=f"New Chat Message from {conversation.display_name}",
                message=f"{instance.message[:100]}{'...' if len(instance.message) > 100 else ''}",
                conversation_id=conversation.id,
                action_url=reverse('admin_dashboard:chat_detail', args=[conversation.id]),
                is_important=True
            )

        if conversation.store and conversation.store.owner:
            vendor = conversation.store.owner
            if vendor.is_active and not admin_users.filter(pk=vendor.pk).exists():
                Notification.objects.create(
                    user=vendor,
                    store=conversation.store,
                    notification_type=Notification.TYPE_CHAT,
                    title=f"New message from {conversation.display_name}",
                    message=f"{instance.message[:100]}{'...' if len(instance.message) > 100 else ''}",
                    conversation_id=conversation.id,
                    action_url=reverse('stores_vendor:customer_message', args=[conversation.id]),
                    is_important=True
                )

    elif instance.sender_type == 'admin':
        if conversation.user:
            Notification.objects.create(
                user=conversation.user,
                notification_type=Notification.TYPE_CHAT,
                title="Support Team Replied to Your Message",
                message=f"{instance.message[:100]}{'...' if len(instance.message) > 100 else ''}",
                conversation_id=conversation.id,
                action_url=reverse('users:chat_conversation', args=[conversation.id]),
                is_important=True
            )


# Import models here to avoid circular imports
from django.db import models
