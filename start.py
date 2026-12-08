import os
import sys

port = os.environ.get("PORT")
print(f"[start] PORT env var = {port!r}", flush=True)
if not port:
    print("[start] WARNING: PORT is not set by Render. Defaulting to 10000.", flush=True)
    port = "10000"

print(f"[start] Binding gunicorn to 0.0.0.0:{port}", flush=True)
sys.stdout.flush()

os.execvp(
    "gunicorn",
    ["gunicorn", "e_stores.wsgi:application",
     "--bind", f"0.0.0.0:{port}",
     "--workers", "1",
     "--timeout", "120",
     "--log-level", "debug"],
)