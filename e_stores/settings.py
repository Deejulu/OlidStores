import os
from pathlib import Path
from urllib.parse import urlsplit
import dj_database_url
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent

# Load local environment variables from a .env file in the project root.
# This makes local development easier and avoids repeated manual shell export.
ENV_PATH = BASE_DIR / '.env'
if ENV_PATH.exists():
    with ENV_PATH.open() as env_file:
        for line in env_file:
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            if '=' not in line:
                continue
            key, value = line.split('=', 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and not os.getenv(key):
                os.environ[key] = value

# SECURITY WARNING: keep the secret key used in production secret!
# Fail loudly at startup if SECRET_KEY is not set via environment variable
SECRET_KEY = os.getenv('DJANGO_SECRET_KEY')
if not SECRET_KEY:
    raise ImproperlyConfigured(
        'DJANGO_SECRET_KEY environment variable is required. '
        'Set it in your .env file or environment before starting the server.'
    )

# SECURITY WARNING: don't run with debug turned on in production!
# DEBUG defaults to False — only enable via explicit env var in local development
DEBUG = os.getenv('DJANGO_DEBUG', 'False').lower() in ('1', 'true', 'yes')

# Render supplies these values for the active service. Keep the environment
# variable configurable so custom domains and non-Render deployments work too.
RENDER_EXTERNAL_URL = os.getenv('RENDER_EXTERNAL_URL', '').strip()
RENDER_EXTERNAL_HOSTNAME = os.getenv('RENDER_EXTERNAL_HOSTNAME', '').strip()
render_url = RENDER_EXTERNAL_URL
if render_url and '://' not in render_url:
    render_url = f'https://{render_url}'
render_url_parts = urlsplit(render_url) if render_url else None
render_hostname = (
    render_url_parts.hostname
    if render_url_parts and render_url_parts.scheme in ('http', 'https')
    else ''
)

ALLOWED_HOSTS = [
    host.strip()
    for host in os.getenv(
        'DJANGO_ALLOWED_HOSTS', 'localhost,127.0.0.1,testserver'
    ).split(',')
    if host.strip()
]
for host in (RENDER_EXTERNAL_HOSTNAME, render_hostname):
    if host and host not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(host)

# CSRF Trusted Origins — required for HTTPS proxies (Render) and local dev
CSRF_TRUSTED_ORIGINS = [
    'http://localhost:8000',
    'http://127.0.0.1:8000',
]
# Allow env var to override/add additional origins
env_origins = os.getenv('CSRF_TRUSTED_ORIGINS', '')
if env_origins:
    for origin in env_origins.split(','):
        origin = origin.strip()
        if origin and origin not in CSRF_TRUSTED_ORIGINS:
            CSRF_TRUSTED_ORIGINS.append(origin)

if render_url_parts and render_url_parts.scheme in ('http', 'https'):
    render_origin = f'{render_url_parts.scheme}://{render_url_parts.netloc}'
    if render_origin not in CSRF_TRUSTED_ORIGINS:
        CSRF_TRUSTED_ORIGINS.append(render_origin)
elif RENDER_EXTERNAL_HOSTNAME:
    render_origin = f'https://{RENDER_EXTERNAL_HOSTNAME}'
    if render_origin not in CSRF_TRUSTED_ORIGINS:
        CSRF_TRUSTED_ORIGINS.append(render_origin)

INSTALLED_APPS = [
	'django.contrib.admin',
	'django.contrib.auth',
	'django.contrib.contenttypes',
	'django.contrib.sessions',
	'django.contrib.messages',
	'django.contrib.staticfiles',
	'django.contrib.humanize',
	'core',
	'stores.apps.StoresConfig',
	'products.apps.ProductsConfig',
	'delivery.apps.DeliveryConfig',
	'orders.apps.OrdersConfig',
	'users',
	'admin_dashboard',
	'doc_converter',
	'crispy_forms',
	'crispy_bootstrap5',
	'axes',  # Login rate limiting and brute force protection
]

CRISPY_ALLOWED_TEMPLATE_PACKS = "bootstrap5"
CRISPY_TEMPLATE_PACK = "bootstrap5"

AUTH_USER_MODEL = 'users.CustomUser'

# Authentication backends (django-axes requires this)
AUTHENTICATION_BACKENDS = [
	'axes.backends.AxesStandaloneBackend',  # Axes must be first
	'django.contrib.auth.backends.ModelBackend',  # Default Django auth
]

MIDDLEWARE = [
	'django.middleware.security.SecurityMiddleware',
	'whitenoise.middleware.WhiteNoiseMiddleware',
	'django.middleware.gzip.GZipMiddleware',       # Compress responses (must be near top)
	'django.contrib.sessions.middleware.SessionMiddleware',
	'django.middleware.common.CommonMiddleware',
	'django.middleware.csrf.CsrfViewMiddleware',
	'django.contrib.auth.middleware.AuthenticationMiddleware',
	'axes.middleware.AxesMiddleware',  # Login rate limiting (must be after AuthenticationMiddleware)
	'django.contrib.messages.middleware.MessageMiddleware',
	'django.middleware.clickjacking.XFrameOptionsMiddleware',
	'e_stores.middleware.MediaLoggingMiddleware',  # Log media file access
	'users.middleware.VerificationMiddleware',  # Enforce email/phone verification
]

ROOT_URLCONF = 'e_stores.urls'

TEMPLATES = [
	{
		'BACKEND': 'django.template.backends.django.DjangoTemplates',
		'DIRS': [BASE_DIR / 'templates'],
		# APP_DIRS must be False when using custom loaders
		'APP_DIRS': DEBUG,  # True in development, False in production
		'OPTIONS': {
			'context_processors': [
				'django.template.context_processors.debug',
				'django.template.context_processors.request',
				'django.contrib.auth.context_processors.auth',
				'django.contrib.messages.context_processors.messages',
				'products.context_processors.categories_footer',
				'products.context_processors.search_categories',
				'core.context_processors.site_contact',
				'orders.context_processors.cart_count',
				'admin_dashboard.context_processors.admin_notifications',
				'core.context_processors.customer_notifications',
				'stores.context_processors.marketplace_navigation',
				'stores.context_processors.last_visited_shop',
			],
		},
	},
]

# Add template caching in production for 30-50% speed boost
if not DEBUG:
	TEMPLATES[0]['OPTIONS']['loaders'] = [
		('django.template.loaders.cached.Loader', [
			'django.template.loaders.filesystem.Loader',
			'django.template.loaders.app_directories.Loader',
		]),
	]

WSGI_APPLICATION = 'e_stores.wsgi.application'

DATABASE_URL = os.getenv('DATABASE_URL')
if not DATABASE_URL:
    DATABASE_URL = f'sqlite:///{BASE_DIR / "db.sqlite3"}'

DATABASE_SSL_MODE = os.getenv('DATABASE_SSL_MODE', '').strip() or None
DATABASE_CONNECT_TIMEOUT = int(os.getenv('DATABASE_CONNECT_TIMEOUT', '10'))
DATABASES = {
    'default': dj_database_url.parse(
        DATABASE_URL,
        conn_max_age=30,  # 30s - less than Render PG idle timeout (~60s)
        ssl_require=False,
    )
}

DATABASES['default'].setdefault('OPTIONS', {})
if DATABASES['default']['ENGINE'] != 'django.db.backends.sqlite3':
    DATABASES['default']['OPTIONS']['connect_timeout'] = DATABASE_CONNECT_TIMEOUT

    # PostgreSQL keepalive to prevent "SSL SYSCALL error: EOF detected" on Render
    # These TCP keepalive settings send periodic packets to keep the connection alive
    DATABASES['default']['OPTIONS']['keepalives'] = 1
    DATABASES['default']['OPTIONS']['keepalives_idle'] = 30
    DATABASES['default']['OPTIONS']['keepalives_interval'] = 10
    DATABASES['default']['OPTIONS']['keepalives_count'] = 5

    if DATABASE_SSL_MODE:
        DATABASES['default']['OPTIONS']['sslmode'] = DATABASE_SSL_MODE
    elif not DEBUG:
        DATABASES['default']['OPTIONS']['sslmode'] = 'require'
else:
    # SQLite allows exactly one writer at a time. With the default rollback
    # journal, any open reader blocks that writer, so a slow page load or a
    # background seed task could make an ordinary signup or login fail with
    # "database is locked". Three settings remove the contention:
    #   WAL         - readers and the writer run concurrently.
    #   busy_timeout- a writer WAITS for the lock instead of failing at once.
    #   IMMEDIATE   - transactions take the write lock up front, so they cannot
    #                 fail on the deferred read-to-write upgrade at COMMIT.
    # CONN_MAX_AGE is also dropped to 0: unlike Postgres/MySQL, a pooled
    # SQLite connection that is held open keeps a read transaction alive and
    # keeps contributing to the contention it is meant to avoid.
    DATABASES['default']['CONN_MAX_AGE'] = 0
    DATABASES['default']['OPTIONS'].update({
        'timeout': 20,
        'transaction_mode': 'IMMEDIATE',
        'init_command': (
            # busy_timeout FIRST: journal_mode=WAL needs a brief exclusive lock,
            # so it must only run once the connection is willing to wait for it.
            'PRAGMA busy_timeout=20000;'
            'PRAGMA journal_mode=WAL;'
            'PRAGMA synchronous=NORMAL;'
        ),
    })

CACHE_TTL = int(os.getenv('CACHE_TTL', '300'))

# Multi-tenant deployment flag. The tenant layer ships dark: every existing
# product, category and order belongs to the default store, vendor signup and
# vendor dashboards stay off, and the storefront behaves exactly as it did
# before the store foreign keys existed. Flip this on only once the store
# routing, scoping layer and vendor dashboard have landed.
VENDOR_MODE = os.getenv('VENDOR_MODE', 'False').lower() in ('1', 'true', 'yes', 'on')

# Wire each vendor's payout: create their Paystack subaccount and split group,
# and send the split code with every charge on their shop. OFF by default and
# inert while off - no subaccount is created and no charge is split. It stays off
# until P0-a has confirmed the refund behaviour and the vendor terms have been
# signed, because a partial refund against a settled transaction may debit the
# vendor's bank automatically, which "no automated clawback" does not describe.
SPLIT_ENABLED = os.getenv('SPLIT_ENABLED', 'False').lower() in ('1', 'true', 'yes', 'on')

# Confirming a Nigerian bank account belongs to the name on it. Paystack cannot
# do this - probed live, it accepted account 0000000000 twice at the same bank
# and returned an unrelated name both times, and rejected a different number
# outright - so a Paystack subaccount is NOT a verification and the account_name
# it hands back is not evidence. NIBSS NIP Lookup answers the question properly
# and is a pure read.
#
# Without a key the vendor payout form falls back to the old Paystack behaviour
# and says so on the page, rather than failing outright.
NIBSS_API_KEY = os.getenv('NIBSS_API_KEY', '')
NIBSS_BASE_URL = os.getenv('NIBSS_BASE_URL', 'https://lookup.nibss-plc.com.ng')

# Publish sample/demo rows on public pages. OFF by default, and it must stay OFF
# on any real deployment: the sample-data tool can target any store, so leaving
# it on would put demo stock in front of customers. Set it True locally when you
# want to look at a populated marketplace rather than an empty one.
SHOW_SAMPLE_DATA = os.getenv('SHOW_SAMPLE_DATA', 'False').lower() in ('1', 'true', 'yes', 'on')

# Cache Configuration with Redis support for production
# For development: uses local memory cache (fast, simple)
# For production: set REDIS_URL environment variable for Redis backend
REDIS_URL = os.getenv('REDIS_URL', '')

# Driving-distance pricing. OSRM returns the road distance between the shop's
# base coordinates and the customer's selected town/LGA. The pricing engine
# falls back to Haversine distance when the router is unavailable.
DELIVERY_ROUTING_ENABLED = os.getenv('DELIVERY_ROUTING_ENABLED', 'True').lower() in (
	'1', 'true', 'yes', 'on'
)
DELIVERY_ROUTING_URL = os.getenv(
	'DELIVERY_ROUTING_URL', 'https://router.project-osrm.org'
).strip()
DELIVERY_ROUTING_TIMEOUT = float(os.getenv('DELIVERY_ROUTING_TIMEOUT', '2.5'))
DELIVERY_ROUTING_CACHE_TTL = int(os.getenv('DELIVERY_ROUTING_CACHE_TTL', '86400'))

if REDIS_URL:
    # Production: Use Redis for distributed caching (recommended for Render, Heroku, etc.)
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.redis.RedisCache',
            'LOCATION': REDIS_URL,
            'OPTIONS': {
                'CLIENT_CLASS': 'django_redis.client.DefaultClient',
                'SOCKET_CONNECT_TIMEOUT': 5,
                'SOCKET_TIMEOUT': 5,
                'CONNECTION_POOL_KWARGS': {'max_connections': 50},
                'COMPRESSOR': 'django_redis.compressors.zlib.ZlibCompressor',
            },
            'KEY_PREFIX': 'estore',
            'TIMEOUT': CACHE_TTL,
        }
    }
    SESSION_ENGINE = 'django.contrib.sessions.backends.cache'
    SESSION_CACHE_ALIAS = 'default'
else:
    # Development: Use local memory cache (faster for single-server development)
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
            'LOCATION': 'e-stores-cache',
            'OPTIONS': {
                'MAX_ENTRIES': 1000,
            },
            'TIMEOUT': CACHE_TTL,
        }
    }

AUTH_PASSWORD_VALIDATORS = [
	{
		'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
	},
	{
		'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
	},
	{
		'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
	},
	{
		'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
	},
]

LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'UTC'
USE_I18N = True
USE_TZ = True

STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STATICFILES_DIRS = [BASE_DIR / 'static']
# WhiteNoise: serve compressed static files and cache them in browsers for 1 year
WHITENOISE_MAX_AGE = 31536000  # 1 year in seconds
WHITENOISE_AUTOREFRESH = DEBUG  # Auto-refresh in dev, skip in prod for speed

MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

# File upload limits - increased for video backgrounds (50MB max)
DATA_UPLOAD_MAX_MEMORY_SIZE = 52428800  # 50MB
DATA_UPLOAD_MAX_NUMBER_FIELDS = 10000  # delivery forms may submit thousands of town checkboxes
FILE_UPLOAD_MAX_MEMORY_SIZE = 52428800  # 50MB

# Supabase-specific envs
SUPABASE_URL = os.getenv('SUPABASE_URL')
SUPABASE_SERVICE_ROLE_KEY = os.getenv('SUPABASE_SERVICE_ROLE_KEY')
SUPABASE_STORAGE_BUCKET = os.getenv('SUPABASE_STORAGE_BUCKET')

# AWS / S3-compatible envs (for real AWS or other S3 providers)
AWS_ACCESS_KEY_ID = os.getenv('AWS_ACCESS_KEY_ID')
AWS_SECRET_ACCESS_KEY = os.getenv('AWS_SECRET_ACCESS_KEY')
AWS_STORAGE_BUCKET_NAME = os.getenv('AWS_STORAGE_BUCKET_NAME') or SUPABASE_STORAGE_BUCKET
AWS_S3_REGION_NAME = os.getenv('AWS_S3_REGION_NAME', None)
AWS_S3_CUSTOM_DOMAIN = os.getenv('AWS_S3_CUSTOM_DOMAIN', None)
AWS_QUERYSTRING_AUTH = os.getenv('AWS_QUERYSTRING_AUTH', 'False').lower() in ('1','true','yes')

# Determine storage backend and MEDIA_URL
if SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY and SUPABASE_STORAGE_BUCKET:
	# Use custom Supabase storage backend
	STORAGE_BACKEND = 'e_stores.storage_backends.SupabaseStorage'
	MEDIA_URL = f"{SUPABASE_URL.rstrip('/')}/storage/v1/object/public/{SUPABASE_STORAGE_BUCKET}/"
elif AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY and AWS_STORAGE_BUCKET_NAME:
	# Use S3-compatible storage
	STORAGE_BACKEND = 'storages.backends.s3boto3.S3Boto3Storage'
	AWS_S3_ENDPOINT_URL = os.getenv('AWS_S3_ENDPOINT_URL', None)
	if AWS_S3_CUSTOM_DOMAIN:
		MEDIA_URL = f'https://{AWS_S3_CUSTOM_DOMAIN}/'
	else:
		MEDIA_URL = f'https://{AWS_STORAGE_BUCKET_NAME}.s3.amazonaws.com/'
else:
	# Local filesystem storage (development / fallback)
	STORAGE_BACKEND = 'django.core.files.storage.FileSystemStorage'
	MEDIA_URL = '/media/'

# Django 6+ STORAGES configuration (replaces deprecated DEFAULT_FILE_STORAGE)
STORAGES = {
	'default': {
		'BACKEND': STORAGE_BACKEND,
	},
	'staticfiles': {
		'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage',
	},
}

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Paystack keys — MUST be set via environment variables, no hardcoded defaults
PAYSTACK_PUBLIC = os.getenv('PAYSTACK_PUBLIC_KEY', '')
PAYSTACK_SECRET = os.getenv('PAYSTACK_SECRET_KEY', '')

if not PAYSTACK_PUBLIC or not PAYSTACK_SECRET:
    import warnings
    warnings.warn(
        'Paystack keys are not configured. Set PAYSTACK_PUBLIC_KEY and '
        'PAYSTACK_SECRET_KEY environment variables to enable payments.'
    )

# Contact page settings
CONTACT_NOTIFY_EMAIL = os.getenv('CONTACT_NOTIFY_EMAIL', '')
CONTACT_RATE_LIMIT_PER_HOUR = int(os.getenv('CONTACT_RATE_LIMIT_PER_HOUR', '6'))

# Email Configuration
EMAIL_BACKEND = os.getenv('EMAIL_BACKEND', 'django.core.mail.backends.smtp.EmailBackend')
backend_name = EMAIL_BACKEND.lower()
if backend_name == 'brevo':
    EMAIL_BACKEND = 'e_stores.email_backends.BrevoEmailBackend'
elif backend_name == 'resend':
    EMAIL_BACKEND = 'e_stores.email_backends.ResendEmailBackend'

EMAIL_HOST = os.getenv('EMAIL_HOST', 'smtp.gmail.com')
EMAIL_PORT = int(os.getenv('EMAIL_PORT', '587'))
EMAIL_USE_TLS = os.getenv('EMAIL_USE_TLS', 'True').lower() in ('1', 'true', 'yes')
EMAIL_HOST_USER = os.getenv('EMAIL_HOST_USER', '')
EMAIL_HOST_PASSWORD = os.getenv('EMAIL_HOST_PASSWORD', '')
EMAIL_USE_SSL = os.getenv('EMAIL_USE_SSL', 'False').lower() in ('1', 'true', 'yes')

BREVO_API_KEY = os.getenv('BREVO_API_KEY', '')
BREVO_SENDER_EMAIL = os.getenv('BREVO_SENDER_EMAIL', EMAIL_HOST_USER or 'webmaster@localhost')
BREVO_SENDER_NAME = os.getenv('BREVO_SENDER_NAME', 'Olid Stores')
RESEND_API_KEY = os.getenv('RESEND_API_KEY', '')
RESEND_SENDER_EMAIL = os.getenv('RESEND_SENDER_EMAIL', EMAIL_HOST_USER or 'webmaster@localhost')
RESEND_SENDER_NAME = os.getenv('RESEND_SENDER_NAME', 'Olid Stores')
EMAIL_SEND_TIMEOUT = int(os.getenv('EMAIL_SEND_TIMEOUT', '10'))

# Default from email
DEFAULT_FROM_EMAIL = os.getenv(
    'DEFAULT_FROM_EMAIL',
    BREVO_SENDER_EMAIL or RESEND_SENDER_EMAIL or EMAIL_HOST_USER or 'webmaster@localhost'
)
EMAIL_SUBJECT_PREFIX = os.getenv('EMAIL_SUBJECT_PREFIX', '[Olid Stores] ')

# Twilio SMS Configuration
TWILIO_ACCOUNT_SID = os.getenv('TWILIO_ACCOUNT_SID', '')
TWILIO_AUTH_TOKEN = os.getenv('TWILIO_AUTH_TOKEN', '')
TWILIO_PHONE_NUMBER = os.getenv('TWILIO_PHONE_NUMBER', '')  # e.g., '+1234567890'

# OTP Verification Settings
OTP_EXPIRY_MINUTES = int(os.getenv('OTP_EXPIRY_MINUTES', '10'))
OTP_MAX_ATTEMPTS = 5
# Set to True to print OTP codes instead of sending real emails
OTP_DEBUG_MODE = os.getenv('OTP_DEBUG_MODE', 'False').lower() in ('1', 'true', 'yes')

# =============================================================================
# PRODUCTION SECURITY SETTINGS (HTTPS-only)
# =============================================================================
# These settings are ONLY active when DEBUG=False (production on Render).
# When DEBUG=True (local development), they are all skipped so the dev server
# works over plain HTTP at http://127.0.0.1:8000 without CSRF/SSL issues.
#
# IMPORTANT: Do NOT hardcode these to True — it breaks local development.
# If you previously ran with DEBUG=False locally, your browser may have HSTS
# cached for 127.0.0.1. To fix ERR_SSL_PROTOCOL_ERROR:
#   - Chrome: chrome://net-internals/#hsts → "Delete domain" 127.0.0.1
#   - Firefox: Clear history → Active Logins / Site settings
#   - Edge: edge://net-internals/#hsts → "Delete domain" 127.0.0.1
# =============================================================================
if not DEBUG:
	SECURE_SSL_REDIRECT = True
	SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

	# HSTS (HTTP Strict Transport Security) — tells browsers to always use HTTPS
	SECURE_HSTS_SECONDS = 31536000  # 1 year
	SECURE_HSTS_INCLUDE_SUBDOMAINS = True
	SECURE_HSTS_PRELOAD = True

	# Secure Cookies — only sent over HTTPS
	SESSION_COOKIE_SECURE = True
	CSRF_COOKIE_SECURE = True
	SESSION_COOKIE_HTTPONLY = True
	CSRF_COOKIE_HTTPONLY = False  # Must be False so JS can read the CSRF token for AJAX requests (cart, wishlist, etc.)

	# Browser Security Headers
	SECURE_BROWSER_XSS_FILTER = True
	SECURE_CONTENT_TYPE_NOSNIFF = True
	X_FRAME_OPTIONS = 'DENY'

	# Referrer Policy
	SECURE_REFERRER_POLICY = 'same-origin'

# Django Axes: Login Rate Limiting & Brute Force Protection
AXES_FAILURE_LIMIT = 5  # Lock account after 5 failed login attempts
AXES_COOLOFF_TIME = 1  # Lock duration in hours (1 hour)
AXES_RESET_ON_SUCCESS = True  # Reset failure count on successful login
AXES_LOCKOUT_TEMPLATE = None  # Use default Django login form with error message
AXES_LOCKOUT_PARAMETERS = [['username']]  # Track by username only (IP tracking is unreliable behind Render's proxy)
AXES_ENABLE_ACCESS_FAILURE_LOG = True  # Log all failed attempts
AXES_VERBOSE = True  # Enable detailed logging
# Whitelist local development IPs
AXES_NEVER_LOCKOUT_WHITELIST = True
AXES_IP_WHITELIST = ['127.0.0.1', 'localhost']

# Logging Configuration
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'verbose': {
            'format': '[{levelname}] {asctime} {name} {module} {funcName}: {message}',
            'style': '{',
        },
        'simple': {
            'format': '[{levelname}] {message}',
            'style': '{',
        },
    },
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
            'formatter': 'verbose',
        },
    },
    'loggers': {
        'django': {
            'handlers': ['console'],
            'level': os.getenv('DJANGO_LOG_LEVEL', 'INFO'),
            'propagate': False,
        },
        'django.core.files.storage': {
            'handlers': ['console'],
            'level': os.getenv('STORAGE_LOG_LEVEL', 'WARNING'),
            'propagate': False,
        },
        'storages': {
            'handlers': ['console'],
            'level': os.getenv('STORAGE_LOG_LEVEL', 'WARNING'),
            'propagate': False,
        },
        'boto3': {
            'handlers': ['console'],
            'level': os.getenv('STORAGE_LOG_LEVEL', 'WARNING'),
            'propagate': False,
        },
        'botocore': {
            'handlers': ['console'],
            'level': os.getenv('STORAGE_LOG_LEVEL', 'WARNING'),
            'propagate': False,
        },
        's3transfer': {
            'handlers': ['console'],
            'level': os.getenv('STORAGE_LOG_LEVEL', 'WARNING'),
            'propagate': False,
        },
        'security': {
            'handlers': ['console'],
            'level': 'WARNING',
            'propagate': False,
        },
        'axes': {
            'handlers': ['console'],
            'level': 'WARNING',
            'propagate': False,
        },
    },
    'root': {
        'handlers': ['console'],
        'level': 'INFO',
    },
}

# During `manage.py test` runs, skip the ManifestStaticFilesStorage requirement
# (which needs collectstatic to have been run) and use plain file-system storage.
import sys
if 'test' in sys.argv:
    STORAGES['staticfiles']['BACKEND'] = 'django.contrib.staticfiles.storage.StaticFilesStorage'

    # Keep the suite off the network. Without this, every test that touches an
    # OTP or order notification opens a real SMTP connection to EMAIL_HOST and
    # blocks on the connect timeout - about 21s per send on a machine with no
    # outbound port 587, which is most of the suite's wall time.
    EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'

    # PBKDF2 at production iterations costs ~3.4s per password hash here, and
    # the suite creates users and OTPs constantly. Same algorithm, so the
    # hashing tests that assert a `pbkdf2_` prefix still mean something, with
    # iterations lowered to the minimum Django accepts.
    PASSWORD_HASHERS = [
        'e_stores.settings.FastTestPBKDF2PasswordHasher',
    ]

    # Rate limiting and OTP locks would otherwise make one test's failed logins
    # lock the next test's account.
    AXES_ENABLED = False

# Keep the loose diagnostic scripts in the project root out of test discovery.
TEST_RUNNER = 'e_stores.test_runner.AppTestRunner'


class FastTestPBKDF2PasswordHasher:
    """PBKDF2 at the minimum iteration count Django accepts.

    Referenced by dotted path from PASSWORD_HASHERS above. Defined last so it
    does not shadow any real setting; it is only ever reached under `test`.
    """

    algorithm = 'pbkdf2_sha256'
    iterations = 1000
    salt_entropy = 64

    def salt(self):
        import secrets

        return secrets.choice('abcdefghijklmnopqrstuvwxyz0123456789') * self.salt_entropy

    def encode(self, password, salt):
        import hashlib

        h = hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), self.iterations)
        return f'pbkdf2_sha256${self.iterations}${salt}${h.hex()}'

    def verify(self, password, encoded):
        import hashlib

        try:
            algorithm, iterations, salt, _ = encoded.split('$', 3)
        except ValueError:
            return False
        if algorithm != self.algorithm:
            return False
        h = hashlib.pbkdf2_hmac(
            'sha256', password.encode(), salt.encode(), int(iterations)
        )
        return h.hex() == encoded.split('$', 3)[3]

    def safe_summary(self, encoded):
        import hashlib

        _, iterations, salt, _ = encoded.split('$', 3)
        return {
            'algorithm': self.algorithm,
            'iterations': int(iterations),
            'salt': salt[:6] + '...',
            'hash': hashlib.sha256(salt.encode()).hexdigest()[:6] + '...',
        }

    def must_update(self, encoded):
        return False

    def harden_runtime(self, password, encoded):
        return False


if 'test' not in sys.argv:
    import hashlib
    import re

    from django.contrib.auth.hashers import PBKDF2PasswordHasher
    from django.utils.crypto import constant_time_compare

    # The project's previous hasher stored the PBKDF2 digest as hex; Django's
    # stock hasher uses base64. This subclass keeps verifying legacy hex hashes
    # (so existing accounts keep logging in) and re-encodes them to base64 on a
    # successful login (must_update -> setter).
    _LEGACY_HEX_DIGEST = re.compile(r'^[0-9a-f]{64}$')

    class ProductionPBKDF2PasswordHasher(PBKDF2PasswordHasher):
        """PBKDF2 hasher that accepts legacy hex digests and migrates them."""

        algorithm = 'pbkdf2_sha256'
        iterations = 1_200_000
        digest = hashlib.sha256

        def _is_legacy(self, digest):
            return bool(_LEGACY_HEX_DIGEST.match(digest or ''))

        def encode(self, password, salt, iterations=None):
            # New passwords always use Django's base64 format.
            return super().encode(password, salt, iterations)

        def verify(self, password, encoded):
            try:
                algorithm, iterations, salt, digest = encoded.split('$', 3)
            except ValueError:
                return False
            if algorithm != self.algorithm:
                return False
            try:
                iterations = int(iterations)
            except (TypeError, ValueError):
                return False
            if self._is_legacy(digest):
                h = hashlib.pbkdf2_hmac(
                    'sha256', password.encode(), salt.encode(), iterations,
                )
                return constant_time_compare(h.hex(), digest)
            encoded_2 = self.encode(password, salt, iterations)
            return constant_time_compare(encoded, encoded_2)

        def must_update(self, encoded):
            try:
                algorithm, iterations, salt, digest = encoded.split('$', 3)
            except ValueError:
                return True
            if self._is_legacy(digest):
                return True
            try:
                iterations = int(iterations)
            except (TypeError, ValueError):
                return True
            if iterations != self.iterations:
                return True
            from django.contrib.auth.hashers import must_update_salt
            return must_update_salt(salt, self.salt_entropy)

        def decode(self, encoded):
            algorithm, iterations, salt, digest = encoded.split('$', 3)
            return {
                'algorithm': algorithm,
                'iterations': int(iterations),
                'salt': salt,
                'hash': digest,
            }

        def safe_summary(self, encoded):
            decoded = self.decode(encoded)
            return {
                'algorithm': decoded['algorithm'],
                'iterations': decoded['iterations'],
                'salt': decoded['salt'][:6] + '...',
                'hash': decoded['hash'][:6] + '...',
            }

    PASSWORD_HASHERS = ['e_stores.settings.ProductionPBKDF2PasswordHasher']
