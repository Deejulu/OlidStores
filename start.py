import os
import sys

port = int(os.environ.get("PORT", "10000"))
print(f"[start] PORT = {port}", flush=True)

# Minimal HTTP server that binds to PORT and responds to health checks
from http.server import HTTPServer, BaseHTTPRequestHandler

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(b"OK")
    def log_message(self, *args):
        pass

print(f"[start] Binding minimal server to 0.0.0.0:{port}", flush=True)
sys.stdout.flush()

server = HTTPServer(("0.0.0.0", port), Handler)
print(f"[start] Listening on 0.0.0.0:{port}", flush=True)
sys.stdout.flush()
server.serve_forever()