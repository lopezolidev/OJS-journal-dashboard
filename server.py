"""HTTP server for the OJS Metadata Audit Dashboard."""

from __future__ import annotations

from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
from urllib.parse import urlparse

from ojs_client import OJSClient, load_config, load_dotenv

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = (BASE_DIR / "static").resolve()
ENV_PATH = BASE_DIR / ".env"


class DashboardHandler(BaseHTTPRequestHandler):
    """Serves dashboard static assets and the live OJS metadata audit API."""

    server_version = "OJSMetadataDashboard/1.0"

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store, max-age=0")
        self.end_headers()
        self.wfile.write(body)

    def _serve_static(self, rel_path: str) -> None:
        clean = "index.html" if rel_path in ("", "/") else rel_path.lstrip("/")
        candidate = (STATIC_DIR / clean).resolve()
        try:
            candidate.relative_to(STATIC_DIR)
        except ValueError:
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "Acceso denegado"})
            return

        if not candidate.is_file():
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Recurso no encontrado"})
            return

        content_type, _ = mimetypes.guess_type(str(candidate))
        if not content_type:
            content_type = "application/octet-stream"
        if content_type.startswith("text/") or content_type == "application/javascript":
            content_type = f"{content_type}; charset=utf-8"

        data = candidate.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store, max-age=0")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/api/health":
            self._send_json(HTTPStatus.OK, {"status": "ok"})
            return

        if parsed.path == "/api/audit":
            try:
                config = load_config(str(ENV_PATH))
                report = OJSClient(config).fetch_audit_report()
                self._send_json(HTTPStatus.OK, report)
            except RuntimeError as exc:
                self._send_json(HTTPStatus.BAD_GATEWAY, {"error": str(exc)})
            except Exception as exc:  # pragma: no cover - defensive fallback
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"error": f"Error inesperado al consultar OJS: {exc}"},
                )
            return

        self._serve_static(parsed.path)

    def log_message(self, format: str, *args: object) -> None:
        # Keep logs concise with timestamp and request line.
        super().log_message(format, *args)


def create_server(host: str | None = None, port: int | None = None) -> ThreadingHTTPServer:
    """Create a configured ThreadingHTTPServer instance."""
    file_env = load_dotenv(str(ENV_PATH))
    bind_host = host or os.environ.get("DASHBOARD_HOST") or file_env.get("DASHBOARD_HOST", "127.0.0.1")
    bind_port = int(port if port is not None else (os.environ.get("DASHBOARD_PORT") or file_env.get("DASHBOARD_PORT", "8050")))
    return ThreadingHTTPServer((bind_host, bind_port), DashboardHandler)


def main() -> None:
    server = create_server()
    host, port = server.server_address
    print(f"OJS Metadata Dashboard corriendo en http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServidor detenido.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
