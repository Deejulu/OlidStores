import os
import sys
import threading

port = int(os.environ.get("PORT", "10000"))
print(f"[start] PORT = {port}", flush=True)
sys.stdout.flush()

# Set up Django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "e_stores.settings")
import django
django.setup()

from django.core.wsgi import get_wsgi_application
app = get_wsgi_application()

from wsgiref.simple_server import make_server

print(f"[start] Binding WSGI server to 0.0.0.0:{port}", flush=True)
sys.stdout.flush()

httpd = make_server("0.0.0.0", port, app)
print(f"[start] Listening on 0.0.0.0:{port}", flush=True)
sys.stdout.flush()

# Start the server immediately so Render's port scan passes, then run pending
# migrations in the background (Render's build command already runs migrate, but
# dashboard-configured start commands override it, so we do it here as a safety
# net). The server accepts requests while migrate runs.
def run_migrations():
	from django.core.management import call_command
	call_command('migrate', '--noinput', verbosity=0)

threading.Thread(target=run_migrations, daemon=True).start()

httpd.serve_forever()