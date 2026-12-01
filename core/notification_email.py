"""Email delivery for notifications.

Why this exists: a notification that only lives in the website is invisible to
a vendor who is not sitting at their shop dashboard. Orders, payouts and chat
messages all need to arrive in the recipient's inbox too, so a vendor can act
on them from anywhere.

This module is deliberately thin. It does not create Notification rows — that
is stores.notifications' job. It only turns a Notification row into an email,
using the same async send_mail helper the rest of the site already uses, and
it never raises: a failed email must not roll back the notification that was
just saved.

A recipient without an email address, or with email notifications switched
off, is simply skipped. That is a no-op, not an error.
"""

import logging

from django.conf import settings
from django.core.mail import send_mail

logger = logging.getLogger(__name__)

# Subject prefix the rest of the site already uses, so notification emails are
# recognisable alongside order confirmations and OTPs.
SUBJECT_PREFIX = getattr(settings, 'EMAIL_SUBJECT_PREFIX', '[Olid Stores] ')


def _async_send_mail(subject, message, from_email, recipient_list):
    """Send an email in a thread so a slow SMTP server never blocks the
    request that created the notification."""
    import threading

    def _worker():
        try:
            send_mail(subject, message, from_email, recipient_list)
        except Exception:
            logger.exception('notification email failed to %s', recipient_list)

    threading.Thread(target=_worker, daemon=True).start()


def _icon_for(notification_type):
    return {
        'order': '📦',
        'chat': '💬',
        'vendor': '💰',
        'product': '🏷️',
        'promotion': '📣',
    }.get(notification_type, '🔔')


def send_notification_email(notification, recipient_email, recipient_name=None):
    """Send one notification as an email. Returns True on success path.

    The actual send happens in a background thread; this returns True so the
    caller can record that delivery was attempted. A failure inside the thread
    is logged and swallowed — it must not undo the notification row.
    """
    if not recipient_email:
        return False

    icon = _icon_for(notification.notification_type)
    subject = f"{SUBJECT_PREFIX} {icon} {notification.title}"
    greeting = f"Hi {recipient_name}," if recipient_name else "Hi,"
    body = (
        f"{greeting}\n\n"
        f"{notification.message}\n\n"
        f"Open it here: {notification.action_url or '/'}\n\n"
        f"— The {getattr(settings, 'SITE_NAME', 'Olid Stores')} team"
    )
    _async_send_mail(
        subject,
        body,
        getattr(settings, 'DEFAULT_FROM_EMAIL', None),
        [recipient_email],
    )
    return True


def send_notification_emails(notifications):
    """Fan notification rows out to their recipients' inboxes.

    ``notifications`` is an iterable of Notification rows already saved. Each
    one is emailed to its user's address, if that user has an address and has
    not opted out of email for that type.
    """
    if not notifications:
        return 0

    sent = 0
    for n in notifications:
        user_id = n.user_id
        if not user_id:
            continue
        try:
            from django.contrib.auth import get_user_model
            from users.models_notification import NotificationPreference

            User = get_user_model()
            user = User.objects.filter(pk=user_id).only('email', 'username').first()
            if not user or not getattr(user, 'email', ''):
                continue

            # Respect the same per-type opt-out the in-app fan-out uses.
            pref = NotificationPreference.objects.filter(
                user=user, notification_type=n.notification_type,
            ).first()
            if pref is not None and pref.enabled is False:
                continue

            if send_notification_email(n, user.email, getattr(user, 'username', None)):
                sent += 1
        except Exception:
            logger.exception('notification email failed for notification %s', n.pk)

    return sent