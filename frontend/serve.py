"""Local frontend server with a same-origin API proxy. No dependencies."""

import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class Handler(SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/api/v1/"):
            self.proxy()
        else:
            super().do_GET()

    def do_POST(self):
        if self.path.startswith("/api/v1/"):
            self.proxy()
        else:
            self.send_error(404)

    def proxy(self):
        size = int(self.headers.get("Content-Length", "0"))
        if size > 1024 * 1024:
            self.send_error(413)
            return
        headers = {
            k: self.headers[k]
            for k in ("Content-Type", "Idempotency-Key")
            if k in self.headers
        }
        request = Request(
            self.server.backend + self.path,
            data=self.rfile.read(size) if size else None,
            headers=headers,
            method=self.command,
        )
        try:
            response = urlopen(request, timeout=30)
        except HTTPError as error:
            response = error
        except (URLError, TimeoutError):
            self.send_error(
                502, "Backend unavailable. Start the manager on the configured address."
            )
            return
        with response:
            body = response.read()
            self.send_response(response.code)
            self.send_header(
                "Content-Type", response.headers.get("Content-Type", "application/json")
            )
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=3000)
    parser.add_argument("--backend", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    handler = partial(Handler, directory=str(Path(__file__).parent))
    server = ThreadingHTTPServer(("127.0.0.1", args.port), handler)
    server.backend = args.backend.rstrip("/")
    print(
        f"Frontend: http://localhost:{args.port} | Backend: {server.backend}",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
