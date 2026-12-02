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

        # Render's Postgres column may be varchar(128) on older databases while
        # the model allows 150. Cap the username so it never exceeds the column.
        safe_username = (username or '')[:128]
        admin = User.objects.filter(is_superuser=True).first()
        if admin:
            changed = False
            if admin.username != safe_username:
                admin.username = safe_username
                changed = True
            if admin.email != email:
                admin.email = email
                changed = True
            if not admin.check_password(password):
                admin.set_password(password)
                changed = True
            if not admin.is_staff:
                admin.is_staff = True
                changed = True
            if not admin.is_superuser:
                admin.is_superuser = True
                changed = True
            if changed:
                admin.save()
        else:
            User.objects.create_superuser(username=safe_username, email=email, password=password)
    except Exception as exc:
        import logging
        logging.getLogger(__name__).warning('Admin user creation failed: %s', exc)

# Run synchronously so the admin exists before the first request.
_create_or_update_admin_user()
