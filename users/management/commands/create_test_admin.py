from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model
from e_stores.settings import ProductionPBKDF2PasswordHasher

User = get_user_model()


class Command(BaseCommand):
    help = 'Create a test admin user with known credentials for login testing. Outputs username/password/hash-length so you can verify login works.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--username',
            type=str,
            default='testadmin',
            help='Username for the test admin (default: testadmin)',
        )
        parser.add_argument(
            '--password',
            type=str,
            default='TestPass123!',
            help='Password for the test admin (default: TestPass123! Must be >=8 chars)',
        )

    def handle(self, *args, **options):
        username = options['username']
        password = options['password']

        if len(password) < 8:
            self.stderr.write(self.style.ERROR(
                f'Password too short ({len(password)} chars). Must be at least 8 characters.'
            ))
            return

        # Test hash length before saving
        hasher = ProductionPBKDF2PasswordHasher()
        test_hash = hasher.encode(password, 'a' * 20)
        hash_len = len(test_hash)
        fits_128 = hash_len <= 128

        self.stdout.write(f'Test admin credentials:')
        self.stdout.write(f'  Username: {username}')
        self.stdout.write(f'  Password: {password}')
        self.stdout.write(f'  Generated hash length: {hash_len} chars (limit: 128)')
        self.stdout.write(f'  Fits in varchar(128): {fits_128}')

        if not fits_128:
            self.stderr.write(self.style.ERROR(
                f'Hash exceeds 128 chars — admin creation would fail on Render.'
            ))
            return

        # Create or update
        existing = User.objects.filter(username__iexact=username).first()
        if existing:
            if existing.is_superuser:
                existing.set_password(password)
                existing.is_active = True
                existing.save()
                self.stdout.write(self.style.SUCCESS(
                    f'Updated existing superuser {username} with new password.'
                ))
            else:
                self.stderr.write(self.style.ERROR(
                    f'User {username} exists but is NOT a superuser. Refusing to promote.'
                ))
                return
        else:
            User.objects.create_superuser(username=username, email=f'{username}@test.local', password=password)
            self.stdout.write(self.style.SUCCESS(
                f'Created new superuser {username}.'
            ))

        # Verify login works
        from django.contrib.auth.hashers import check_password
        user = User.objects.get(username__iexact=username)
        password_ok = check_password(password, user.password)
        self.stdout.write(f'  Password verify: {password_ok}')

        self.stdout.write('\nNext steps:')
        self.stdout.write(f'  1. Log in at https://olidstores.onrender.com/accounts/login/')
        self.stdout.write(f'  2. Username: {username}')
        self.stdout.write(f'  3. Password: {password}')
        self.stdout.write(f'  4. If login fails, django-axes lockout may be active (wait 1 hour or clear it)')