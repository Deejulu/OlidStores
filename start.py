import os
import sys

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
httpd.serve_forever()