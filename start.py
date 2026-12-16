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

from django.core.wsgi import get_wsgi_application
app = get_wsgi_application()

from wsgiref.simple_server import make_server

print(f"[start] Binding WSGI server to 0.0.0.0:{port}", flush=True)
sys.stdout.flush()

httpd = make_server("0.0.0.0", port, app)
print(f"[start] Listening on 0.0.0.0:{port}", flush=True)
sys.stdout.flush()
httpd.serve_forever()