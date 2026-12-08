"""Serve the read-only dashboard on loopback for local use or Tailscale Serve."""

from http.server import BaseHTTPRequestHandler, HTTPServer

from applypilot.view import render_dashboard


def serve_dashboard(port: int, allowed_host: str = "") -> None:
    allowed = {"localhost", "127.0.0.1"}
    if allowed_host:
        allowed.add(allowed_host.lower())

    class DashboardHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            host = self.headers.get("Host", "").lower().split(":", 1)[0]
            if host not in allowed:
                self.send_error(403)
                return
            if self.path != "/":
                self.send_error(404)
                return
            body = render_dashboard(live=True).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                "base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
            )
            self.end_headers()
            self.wfile.write(body)

    with HTTPServer(("127.0.0.1", port), DashboardHandler) as server:
        print(f"ApplyPilot dashboard at http://127.0.0.1:{port}/", flush=True)
        server.serve_forever()
