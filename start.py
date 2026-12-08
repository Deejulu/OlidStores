import os
import sys

port = os.environ.get("PORT")
print(f"[start] PORT env var = {port!r}", flush=True)
if not port:
    print("[start] WARNING: PORT is not set by Render. Defaulting to 10000.", flush=True)
    port = "10000"

print(f"[start] Starting Django runserver on 0.0.0.0:{port}", flush=True)
sys.stdout.flush()

os.execvp(
    "python",
    ["python", "manage.py", "runserver", f"0.0.0.0:{port}", "--noreload"],
)