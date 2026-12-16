import os
import sys

port = int(os.environ.get("PORT", "10000"))
print(f"[start] PORT = {port}", flush=True)

# Set up Django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "e_stores.settings")
import django
django.setup()

# Apply any pending migrations on every start so new columns exist before the
# first request. This is the safety net for services whose dashboard-configured
# build/start commands do not run `migrate` (Render dashboard settings override
# render.yaml for existing services).
from django.core.management import call_command
call_command('migrate', '--noinput', verbosity=0)

# Defensive: migration 0019 may be recorded as applied while its column was
# never actually created (partial migration state). Ensure it exists directly,
# regardless of what django_migrations says, so the first request won't 500.
from django.db import connection
with connection.cursor() as cursor:
    cursor.execute("""
        DO $$
        BEGIN
          IF NOT EXISTS (
            SELECT 1 FROM information_schema.columns
            WHERE table_name = 'stores_store' AND column_name = 'commission_override'
          ) THEN
            ALTER TABLE stores_store ADD COLUMN commission_override
              numeric(5,2) NULL
              CHECK (commission_override IS NULL
                     OR (commission_override >= 0 AND commission_override <= 100));
          END IF;
        END $$;
    """)

from django.core.wsgi import get_wsgi_application
app = get_wsgi_application()

from wsgiref.simple_server import make_server

print(f"[start] Binding WSGI server to 0.0.0.0:{port}", flush=True)
sys.stdout.flush()

httpd = make_server("0.0.0.0", port, app)
print(f"[start] Listening on 0.0.0.0:{port}", flush=True)
sys.stdout.flush()
httpd.serve_forever()