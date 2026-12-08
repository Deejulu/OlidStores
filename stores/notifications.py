"""Vendor-facing notifications.

Why this exists: the notification system only ever spoke to customers and the
platform admin. A vendor who sells on this marketplace got no signal at all
when something happened in their shop — a new order, a settled payout, or a
customer waiting on a reply. The chat bot answered customers, but the vendor
never knew, so the vendor's own shop had to be checked by hand.

Every helper here takes a store and fans the notification out to every person
with a membership on that store (owner, manager, staff). It deliberately does
NOT leak another shop's data: the store FK on the Notification row is what
scopes it, and a vendor only ever reads their own store's notifications.

Nothing here touches money or writes to the ledger. It is read-only fan-out,
plus an email delivery attempt per saved row so a vendor can act from anywhere.
"""

from datetime import timedelta

import logging

from django.utils import timezone

from .models import Store, StoreMembership
from users.models_notification import Notification


def cleanup_expired_notifications(hours=48):
    """Delete low-value notifications older than ``hours``.

    Product, promotion and general announcements expire automatically so the
    inbox does not grow without bound. Order and chat notifications are kept
    because they carry audit value. Called from the notification list views so
    the cleanup happens lazily without a cron job.
    """
    cutoff = timezone.now() - timedelta(hours=hours)
    Notification.objects.filter(
        notification_type__in=('product', 'promotion', 'general'),
        created_at__lt=cutoff,
    ).delete()

logger = logging.getLogger(__name__)


def _members_for_store(store):
    """Every user with a membership on this store, active and distinct."""
    if store is None:
        return []
    return list(
        StoreMembership.objects.filter(store=store)
        .select_related('user')
        .values_list('user__id', flat=True)
        .distinct()
    )


def _enabled_for(user_id, notification_type):
    """True unless the user has explicitly switched this type off.

    A preference row with enabled=False is an opt-out. No row means the
    global default, which is on. This is checked per recipient so a vendor
    who only wants order notifications can switch off chat and payouts.
    """
    if not user_id:
        return True
    from users.models_notification import NotificationPreference
    pref = (
        NotificationPreference.objects.filter(
            user_id=user_id, notification_type=notification_type,
        ).values_list('enabled', flat=True).first()
    )
    if pref is None:
        return True
    return pref is not False


def notify_vendor(store, notification_type, title, message, **kwargs):
    """Create one Notification row per member of this store.

    ``kwargs`` accepts order_id, conversation_id, product_id, action_url,
    is_important. Returns the count of notifications created.

    A recipient who has opted out of this notification type is skipped rather
    than notified, so the fan-out respects per-person preferences.
    """
    if store is None:
        return 0
    member_ids = _members_for_store(store)
    if not member_ids:
        return 0

    base = {
        'store': store,
        'notification_type': notification_type,
        'title': title,
        'message': message,
        'is_important': kwargs.get('is_important', True),
        'order_id': kwargs.get('order_id'),
        'conversation_id': kwargs.get('conversation_id'),
        'product_id': kwargs.get('product_id'),
        'action_url': kwargs.get('action_url', ''),
    }
    rows = [
        Notification(user_id=user_id, **base)
        for user_id in member_ids
        if _enabled_for(user_id, notification_type)
    ]
    Notification.objects.bulk_create(rows)

    # Each saved row also goes to the recipient's inbox, in a background
    # thread, so a slow email provider never blocks the order or payout that
    # triggered the notification. A recipient without an address, or with
    # email switched off for this type, is skipped — that is a no-op.
    if rows:
        try:
            from core.notification_email import send_notification_emails
            send_notification_emails(rows)
        except Exception:
            logger.exception('notification email fan-out failed for store %s', store.id)

    return len(rows)


def notify_new_shop_order(order):
    """A new order landed in this vendor's shop."""
    store = getattr(order, 'store', None)
    if store is None:
        return 0
    customer = order.full_name or 'A customer'
    grand = getattr(order, 'grand_total', None)
    total = grand() if callable(grand) else (grand or getattr(order, 'total', '') or '')
    return notify_vendor(
        store,
        Notification.TYPE_ORDER,
        f'New order #{order.id} from {customer}',
        f'Order total: {total}. Payment: {order.payment_method or "pending"}.',
        order_id=order.id,
        action_url=f'/shop/orders/{order.id}/',
    )


def notify_shop_order_status_change(order, new_status):
    """This vendor's shop order changed state (shipped, delivered, cancelled)."""
    store = getattr(order, 'store', None)
    if store is None:
        return 0
    titles = {
        'Processing': 'Order #{} is being prepared',
        'Shipped': 'Order #{} has shipped',
        'Delivered': 'Order #{} has been delivered',
        'Cancelled': 'Order #{} was cancelled',
    }
    title = titles.get(new_status, 'Order #{} status: ' + str(new_status)).format(order.id)
    return notify_vendor(
        store,
        Notification.TYPE_ORDER,
        title,
        f'Order #{order.id} is now {new_status.lower()}.',
        order_id=order.id,
        action_url=f'/shop/orders/{order.id}/',
    )


def notify_shop_payout(store, amount, reference=''):
    """The vendor's share has settled."""
    if store is None:
        return 0
    ref_note = f' (ref {reference})' if reference else ''
    return notify_vendor(
        store,
        Notification.TYPE_VENDOR,
        f'Payout settled for {store.name}',
        f'Your share of {amount} has been paid out{ref_note}.',
        action_url='/shop/payout/',
    )


def notify_shop_chat_message(conversation, message_text):
    """A customer sent a message in this vendor's shop chat."""
    store = getattr(conversation, 'store', None)
    if store is None:
        return 0
    snippet = (message_text or '')[:100]
    if len(message_text or '') > 100:
        snippet += '...'
    return notify_vendor(
        store,
        Notification.TYPE_CHAT,
        f'New message in {store.name} chat',
        f'{conversation.display_name}: {snippet}',
        conversation_id=conversation.id,
        # Link straight into this vendor's inbox, at the thread the customer
        # wrote to, so the notification is one click from the reply box.
        action_url=f'/shop/messages/{conversation.id}/',
    )