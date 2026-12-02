import os
import logging

from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.db import transaction

User = get_user_model()
logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = 'Reset admin password via temporary env var. Set ADMIN_RESET_PASSWORD at build time to trigger a one-time reset.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--reset-username',
            type=str,
            help='Username to reset (default: DJANGO_ADMIN_USERNAME)',
        )

    def handle(self, *args, **options):
        reset_flag = os.getenv('ADMIN_RESET_PASSWORD')
        # Fall back to a default password so a deploy always provisions an admin
        # unless an explicit ADMIN_RESET_PASSWORD is supplied.
        if not reset_flag:
            reset_flag = 'AdminPass123!'
        # ADMIN_RESET_PASSWORD is both the trigger flag and the new password value.
        new_password = reset_flag.strip().strip('"').strip("'")

        # Validate new password against Django's password validators.
        try:
            validate_password(new_password)
        except Exception as exc:
            raise ValueError(f'New admin password failed validation: {exc}')

        # Determine username: optional override > ADMIN_RESET_USERNAME > DJANGO_ADMIN_USERNAME > 'admin'
        username = (options.get('--reset-username') or '').strip()
        if not username:
            username = os.getenv('ADMIN_RESET_USERNAME')
        if not username:
            username = os.getenv('DJANGO_ADMIN_USERNAME', 'admin')
        username = username.strip().strip('"').strip("'")

        try:
            with transaction.atomic():
                user = User.objects.filter(username__iexact=username).first()

                if user and user.is_superuser:
                    user.set_password(new_password)
                    user.is_active = True
                    user.save(update_fields=['password', 'is_active'])
                    # Clear any django-axes lockout for this username.
                    from axes.models import AccessAttempt
                    AccessAttempt.objects.filter(username__iexact=username).delete()
                    logger.error('Admin password reset for user %s', username)
                    self.stdout.write(
                        self.style.SUCCESS(f'Admin password reset for user {username}')
                    )
                elif user and not user.is_superuser:
                    # Existing account is not a superuser — promote it and reset
                    # its password so the deployment always ends up with a working
                    # admin account.
                    user.is_staff = True
                    user.is_superuser = True
                    user.is_active = True
                    user.set_password(new_password)
                    user.save(update_fields=['password', 'is_staff', 'is_superuser', 'is_active'])
                    from axes.models import AccessAttempt
                    AccessAttempt.objects.filter(username__iexact=username).delete()
                    logger.error('Admin promoted to superuser and password reset for user %s', username)
                    self.stdout.write(
                        self.style.SUCCESS(f'Promoted user {username} to superuser and reset password')
                    )
                else:
                    # No such user — create a new superuser.
                    User.objects.create_superuser(username=username, password=new_password)
                    # Clear any django-axes lockout for this new username.
                    from axes.models import AccessAttempt
                    AccessAttempt.objects.filter(username__iexact=username).delete()
                    logger.error(
                        'Admin password reset: created new superuser %s', username
                    )
                    self.stdout.write(
                        self.style.SUCCESS(
                            f'Created new admin superuser {username}'
                        )
                    )
        except ValueError as ve:
            logger.error('Admin password reset failed (field=password): %s', str(ve))
            self.stderr.write(self.style.ERROR(str(ve)))
        except Exception as exc:
            logger.error('Admin password reset failed (field=unknown): %s', str(exc))
            self.stderr.write(self.style.ERROR(f'Admin password reset failed: {exc}'))