import os
import sys

port = os.environ.get("PORT", "10000")
print(f"[start] PORT env var = {port!r}", flush=True)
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