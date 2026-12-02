import os
import threading

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'e_stores.settings')

import django
django.setup()

# Run migrations before the app starts serving requests.
try:
    from django.core.management import call_command
    call_command('migrate', '--noinput', verbosity=0)
except Exception as exc:
    import logging
    logging.getLogger(__name__).warning('Startup migrate failed: %s', exc)

from django.core.wsgi import get_wsgi_application
application = get_wsgi_application()


def _create_or_update_admin_user():
    username = os.getenv('DJANGO_ADMIN_USERNAME')
    password = os.getenv('DJANGO_ADMIN_PASSWORD')
    if not username or not password:
        return

    # Only create/update admin in production-style deployments.
    if os.getenv('DJANGO_DEBUG', 'False').lower() in ('1', 'true', 'yes'):
        return

    email = os.getenv('DJANGO_ADMIN_EMAIL', 'admin@example.com')
    try:
        from django.contrib.auth import get_user_model
        User = get_user_model()

        # Trim whitespace / stray quotes from env values before use.
        username = str(username).strip().strip('"').strip("'")
        password = str(password).strip().strip('"').strip("'")
        email = str(email).strip().strip('"').strip("'")

        if not username or not password:
            return

        # Validate against column max lengths before saving.
        max_username_len = User._meta.get_field('username').max_length or 150
        if len(username) > max_username_len:
            raise ValueError(
                f'DJANGO_ADMIN_USERNAME exceeds max_length={max_username_len}; refusing to create admin.'
            )
        max_email_len = User._meta.get_field('email').max_length or 254
        if len(email) > max_email_len:
            raise ValueError(
                f'DJANGO_ADMIN_EMAIL exceeds max_length={max_email_len}; refusing to create admin.'
            )

        # Create the admin only if none exists; never reset an existing admin's password.
        admin = User.objects.filter(is_superuser=True).first()
        if not admin:
            User.objects.create_superuser(username=username, email=email, password=password)
        else:
            changed = False
            if admin.username != username:
                admin.username = username
                changed = True
            if admin.email != email:
                admin.email = email
                changed = True
            if not admin.is_staff:
                admin.is_staff = True
                changed = True
            if not admin.is_superuser:
                admin.is_superuser = True
                changed = True
            if changed:
                admin.save()

        return
    except Exception as exc:
        import logging
        logging.getLogger(__name__).error(
            'Admin user creation failed (field=%s): %s',
            'username',
            str(exc),
        )

# Run synchronously so the admin exists before the first request.
_create_or_update_admin_user()
