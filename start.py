import os
import sys

port = int(os.environ.get("PORT", "10000"))
print(f"[start] PORT = {port}", flush=True)
sys.stdout.flush()

# Set up Django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "e_stores.settings")
import django
django.setup()

# Ensure critical missing columns exist first (fast). Do not block startup on
# full migrate because a long/timed-out data migration on Render can prevent
# the port from binding and cause restart loops.
try:
    from django.db import connection
    with connection.cursor() as cursor:
        cursor.execute("""
            ALTER TABLE stores_store
            ADD COLUMN IF NOT EXISTS commission_override numeric(5,2) NULL;
        """)
        cursor.execute("""
            ALTER TABLE stores_store
            ADD COLUMN IF NOT EXISTS onboarding_tour_completed boolean NOT NULL DEFAULT false;
        """)
        # Safety net: keep sample vendor base locations aligned (idempotent).
        cursor.execute("""
            UPDATE delivery_storedeliverysettings
            SET base_state = 'Delta', base_lga = 'Uvwie', base_city = 'Effurun'
            WHERE store_id = (SELECT id FROM stores_store WHERE slug = 'sample-ojota-naturals' LIMIT 1);
        """)
    print("[start] critical store columns ensured", flush=True)
except Exception as exc:
    print(f"[start] critical column check failed (continuing): {exc}", flush=True)

# Run pending migrations and town seeding in background so the server can start
# immediately. Seed runs independently of migrate (migrate can be slow/timeout on
# Render) because the Town/DeliveryLocation tables already exist.
import threading

def _run_migrate():
    try:
        from django.core.management import call_command
        call_command('migrate', '--noinput', verbosity=0)
        print("[start] migrate completed", flush=True)
    except Exception as exc:
        print(f"[start] migrate failed (continuing): {exc}", flush=True)

def _run_seed_towns():
    try:
        from delivery.models import Town, DeliveryLocation
        # Ensure base location data exists (needed for town seeding).
        if DeliveryLocation.objects.count() < 700:
            from django.core.management import call_command
            call_command('seed_delivery_zones')
            print("[start] seed_delivery_zones completed", flush=True)
        # Seed when town catalog is missing/incomplete (Render dashboard build may
        # skip seed_nigeria_towns). Full catalog has thousands of rows.
        if Town.objects.count() < 5000:
            from django.core.management import call_command
            call_command('seed_nigeria_towns')
            print("[start] seed_nigeria_towns completed", flush=True)
    except Exception as exc:
        print(f"[start] seed_nigeria_towns failed (continuing): {exc}", flush=True)

threading.Thread(target=_run_migrate, daemon=True).start()
threading.Thread(target=_run_seed_towns, daemon=True).start()


from django.core.wsgi import get_wsgi_application
app = get_wsgi_application()

from socketserver import ThreadingMixIn
from wsgiref.simple_server import WSGIServer, WSGIRequestHandler

class ThreadingWSGIServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True
    allow_reuse_address = True

print(f"[start] Binding WSGI server to 0.0.0.0:{port}", flush=True)
sys.stdout.flush()

httpd = ThreadingWSGIServer(("0.0.0.0", port), WSGIRequestHandler)
httpd.set_app(app)
print(f"[start] Listening on 0.0.0.0:{port}", flush=True)
sys.stdout.flush()
httpd.serve_forever()