"""Email delivery through the EmailJS REST API.

Why this exists: the site used Django's SMTP ``send_mail`` for OTPs and
notifications, which needs an SMTP password, a domain, or a Brevo/Resend key.
EmailJS sends the same mail without any of that — you just give us a service
ID, a template ID and a public key.

This module talks to EmailJS's server-side REST endpoint, not the browser
widget. That matters for the OTP: sending it from the browser would leak the
template ID to every visitor on the signup page. Keeping it server-side means
only this server knows the template, and the client never sees it.

Two templates are expected in your EmailJS dashboard:

  * OTP — variables: otp_code, expiry_minutes, to_name
  * NOTIF — variables: to_name, subject, body, action_url

Set the four values below in ``.env`` and every OTP and notification email
goes through EmailJS instead of SMTP.
"""

import json
import logging
import urllib.request

from django.conf import settings

logger = logging.getLogger(__name__)

EMAILJS_API_URL = 'https://api.emailjs.com/api/v1.1/{service_id}/send'
DEFAULT_TIMEOUT = 10


def _config():
    return {
        'service_id': getattr(settings, 'EMAILJS_SERVICE_ID', ''),
        'template_id': getattr(settings, 'EMAILJS_TEMPLATE_ID', ''),
        'public_key': getattr(settings, 'EMAILJS_PUBLIC_KEY', ''),
        'otp_template_id': getattr(settings, 'EMAILJS_OTP_TEMPLATE_ID', ''),
    }


def _enabled():
    cfg = _config()
    return bool(cfg['service_id'] and cfg['public_key'])


def send_via_emailjs(template_id, service_id, public_key, data):
    """POST one message to the EmailJS REST API. Returns (ok, detail)."""
    if not (template_id and service_id and public_key):
        return False, 'EmailJS not configured: missing service id, template id or public key'

    payload = json.dumps({
        'service_id': service_id,
        'template_id': template_id,
        'public_key': public_key,
        'template_params': data,
    }).encode('utf-8')

    req = urllib.request.Request(
        EMAILJS_API_URL.format(service_id=service_id),
        data=payload,
        headers={
            'Content-Type': 'application/json',
            'User-Agent': 'OlidStores/1.0',
        },
        method='POST',
    )

    try:
        with urllib.request.urlopen(req, timeout=DEFAULT_TIMEOUT) as resp:
            body = resp.read().decode('utf-8', 'ignore')
            if 200 <= resp.status < 300:
                return True, body
            return False, f'HTTP {resp.status}: {body}'
    except urllib.error.HTTPError as e:
        return False, f'EmailJS HTTP {e.code}: {e.read().decode("utf-8", "ignore")[:300]}'
    except Exception as e:
        return False, f'EmailJS request failed: {e}'


def send_otp(email, otp_code, purpose='verification', to_name=None):
    """Send a verification or login OTP through EmailJS.

    Falls back to Django SMTP only when EmailJS is not configured, so the
    existing behaviour is unchanged until you set the four EmailJS values.
    """
    cfg = _config()
    if _enabled():
        template_id = cfg['otp_template_id'] or cfg['template_id']
        ok, detail = send_via_emailjs(
            template_id, cfg['service_id'], cfg['public_key'],
            {
                'otp_code': otp_code,
                'expiry_minutes': getattr(settings, 'OTP_EXPIRY_MINUTES', 10),
                'to_name': to_name or 'there',
                'purpose': purpose,
                'email': email,
            },
        )
        if ok:
            logger.info('OTP sent via EmailJS to %s', email)
            return True, None
        logger.error('EmailJS OTP failed for %s: %s', email, detail)
        return False, detail

    # Fallback to Django SMTP when EmailJS is not configured.
    from users.otp_utils import send_email_otp as _smtp_send
    return _smtp_send(email, otp_code, purpose=purpose)


def send_notification_email(notification, recipient_email, recipient_name=None):
    """Send one notification row through EmailJS.

    Same fallback behaviour as the OTP: EmailJS when configured, Django SMTP
    otherwise. A failed send is logged and swallowed so it cannot undo the
    notification row that was just saved.
    """
    if not recipient_email:
        return False

    cfg = _config()
    if _enabled():
        ok, detail = send_via_emailjs(
            cfg['template_id'], cfg['service_id'], cfg['public_key'],
            {
                'to_name': recipient_name or 'there',
                'to_email': recipient_email,
                'subject': f"{getattr(settings, 'EMAIL_SUBJECT_PREFIX', '[Olid Stores] ')} {notification.title}",
                'body': notification.message,
                'action_url': notification.action_url or '/',
                'notification_type': notification.notification_type,
            },
        )
        if ok:
            return True
        logger.error('EmailJS notification failed for %s: %s', recipient_email, detail)
        return False

    # Fallback to Django SMTP.
    from core.notification_email import send_notification_email as _smtp_send
    return _smtp_send(notification, recipient_email, recipient_name=recipient_name)