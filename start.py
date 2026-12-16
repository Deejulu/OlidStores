import os
import sys

port = int(os.environ.get("PORT", "10000"))
print(f"[start] PORT = {port}", flush=True)
sys.stdout.flush()

# Set up Django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "e_stores.settings")
import django
django.setup()

# Run pending migrations before the server accepts requests. Render's build
# command already ran migrate, so this is normally a fast no-op on deploy.
# Do NOT let a migration timeout/failure prevent the server from starting.
from django.core.management import call_command
try:
    call_command('migrate', '--noinput', verbosity=0)
except Exception as exc:
    print(f"[start] migrate failed (continuing): {exc}", flush=True)

# Defensive: migration 0019 may be recorded as applied while its column was
# never actually created (partial migration state). Ensure it exists directly,
# regardless of what django_migrations says, so the first request won't 500.
try:
    from django.db import connection
    with connection.cursor() as cursor:
        cursor.execute("""
            ALTER TABLE stores_store
            ADD COLUMN IF NOT EXISTS commission_override numeric(5,2) NULL;
        """)
    print("[start] commission_override column ensured", flush=True)
except Exception as exc:
    print(f"[start] commission_override column check failed (continuing): {exc}", flush=True)


from django.core.wsgi import get_wsgi_application
app = get_wsgi_application()

from wsgiref.simple_server import make_server

print(f"[start] Binding WSGI server to 0.0.0.0:{port}", flush=True)
sys.stdout.flush()

httpd = make_server("0.0.0.0", port, app)
print(f"[start] Listening on 0.0.0.0:{port}", flush=True)
sys.stdout.flush()
httpd.serve_forever()