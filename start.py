import os
import sys

port = int(os.environ.get("PORT", "10000"))
print(f"[start] PORT = {port}", flush=True)
sys.stdout.flush()

# Set up Django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "e_stores.settings")
import django
django.setup()

# Apply any pending migrations so new columns exist before the first request.
# Render's port scan waits for an open port, so this must complete quickly.
from django.core.management import call_command
call_command('migrate', '--noinput', verbosity=0)

from django.core.wsgi import get_wsgi_application
app = get_wsgi_application()

from wsgiref.simple_server import make_server

print(f"[start] Binding WSGI server to 0.0.0.0:{port}", flush=True)
sys.stdout.flush()

httpd = make_server("0.0.0.0", port, app)
print(f"[start] Listening on 0.0.0.0:{port}", flush=True)
sys.stdout.flush()
httpd.serve_forever()