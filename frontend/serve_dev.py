"""Development server: serves this folder and proxies /api/* and /health* to the backend.

    API_URL=http://127.0.0.1:8000 python3 serve_dev.py [port]      # default port 5173

Same-origin proxying means no CORS configuration is needed in development, exactly like the nginx
container used in production. Standard library only.
"""
import http.server
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).parent.resolve()
API_URL = os.environ.get("API_URL", "http://127.0.0.1:8000").rstrip("/")
HOP = {"connection", "keep-alive", "transfer-encoding", "upgrade", "proxy-authenticate", "proxy-authorization", "te", "trailers", "host", "content-length"}


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(ROOT), **k)

    def _proxy(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else None
        req = urllib.request.Request(API_URL + self.path, data=body, method=self.command)
        for k, v in self.headers.items():
            if k.lower() not in HOP:
                req.add_header(k, v)
        try:
            resp = urllib.request.urlopen(req, timeout=30)
        except urllib.error.HTTPError as e:
            resp = e
        except Exception:
            self.send_error(502, "Backend unreachable")
            return
        data = resp.read()
        self.send_response(resp.status if hasattr(resp, "status") else resp.code)
        for k, v in resp.headers.items():
            if k.lower() not in HOP:
                self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _is_api(self):
        return self.path.startswith(("/api/", "/health", "/__test__/"))

    def do_GET(self):
        self._proxy() if self._is_api() else super().do_GET()

    def do_HEAD(self):
        self._proxy() if self._is_api() else super().do_HEAD()

    def do_POST(self):
        self._proxy() if self._is_api() else self.send_error(405)

    do_PUT = do_PATCH = do_DELETE = do_POST

    CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
           "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")

    def end_headers(self):
        if not self._is_api():  # keep identical to nginx.conf
            self.send_header("Content-Security-Policy", self.CSP)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def log_message(self, fmt, *args):
        pass


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 5173
    print(f"Frontend on http://127.0.0.1:{port}  ->  API {API_URL}")
    http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
