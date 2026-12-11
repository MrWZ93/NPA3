"""Local interface: JSON over HTTP on 127.0.0.1 with a per-launch token (design doc 6.1)."""
import json
import os
import secrets
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .service import API_VERSION, ApiError

DEFAULT_PORT = 47231
PORT_ATTEMPTS = 20
MAX_BODY_BYTES = 1 << 20
DISCOVERY_FILE = "bridge.json"


def config_directory(directory=None):
    return os.path.abspath(os.path.expanduser(directory or os.environ.get("NPA_CONFIG_DIR") or os.path.join("~", ".npa")))


def discovery_path(directory=None):
    return os.path.join(config_directory(directory), DISCOVERY_FILE)


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "NPA-bridge"
    sys_version = ""

    def log_message(self, format, *args):       # keep the console quiet
        pass

    def _send(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _fail(self, error):
        self._send(error.http_status, {"ok": False, "error": error.to_dict()})

    def _guard(self):
        """Host / Origin / token checks. Returns False after answering when a check fails."""
        bridge = self.server.bridge
        host = (self.headers.get("Host") or "").strip().lower()
        if host not in (f"127.0.0.1:{bridge.port}", f"localhost:{bridge.port}"):
            self._fail(ApiError("unauthorized", "Unexpected Host header", 401))
            return False
        if self.headers.get("Origin") is not None:
            self._fail(ApiError("unauthorized", "Requests from web pages are not accepted", 401))
            return False
        supplied = self.headers.get("Authorization") or ""
        if not secrets.compare_digest(supplied.encode("utf-8"), f"Bearer {bridge.token}".encode("utf-8")):
            self._fail(ApiError("unauthorized", "Missing or wrong token", 401))
            return False
        return True

    def do_GET(self):
        if self._guard():
            self._fail(ApiError("not_found", "Use POST /v1/<method>", 404, {"what": "method"}))

    do_PUT = do_DELETE = do_PATCH = do_GET

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length < 0 or length > MAX_BODY_BYTES:
            self.close_connection = True
            self._fail(ApiError("too_large", "Request body is larger than 1 MB", 413))
            return
        raw = self.rfile.read(length) if length else b""
        if not self._guard():
            return
        parts = self.path.split("?", 1)[0].strip("/").split("/")
        if len(parts) != 2 or parts[0] != f"v{API_VERSION}":
            self._fail(ApiError("not_found", "Use POST /v1/<method>", 404, {"what": "method"}))
            return
        try:
            params = json.loads(raw.decode("utf-8")) if raw.strip() else {}
        except (UnicodeDecodeError, ValueError):
            self._fail(ApiError("invalid_argument", "The request body is not valid JSON", 400))
            return
        kind = (self.headers.get("X-NPA-Actor-Kind") or "script").strip().lower()
        name = (self.headers.get("X-NPA-Actor-Name") or "").strip()
        try:
            result = self.server.bridge.service.call(parts[1], params, actor_kind=kind, actor_name=name)
        except ApiError as error:
            self._fail(error)
        except Exception as error:               # never leak a traceback to the caller
            self._fail(ApiError("internal", f"{type(error).__name__}: {error}", 500))
        else:
            self._send(200, {"ok": True, "result": result})


class Bridge:
    """Start / stop the local interface and maintain ~/.npa/bridge.json while it runs."""

    def __init__(self, service, config_dir=None, port=DEFAULT_PORT):
        self.service = service
        self.config_dir = config_directory(config_dir)
        self.preferred_port = int(port)
        self.port = None
        self.token = None
        self._server = None
        self._thread = None

    @property
    def running(self):
        return self._server is not None

    def start(self):
        if self.running:
            return {"port": self.port, "token": self.token}
        last_error = None
        for offset in range(PORT_ATTEMPTS):
            try:
                server = ThreadingHTTPServer(("127.0.0.1", self.preferred_port + offset), _Handler)
                break
            except OSError as error:
                last_error = error
        else:
            raise OSError(f"No free port in {self.preferred_port}-{self.preferred_port + PORT_ATTEMPTS - 1}: {last_error}")
        server.daemon_threads = True
        server.bridge = self
        self._server, self.port, self.token = server, server.server_address[1], secrets.token_urlsafe(32)
        self._thread = threading.Thread(target=server.serve_forever, name="npa-bridge", daemon=True)
        self._thread.start()
        self._write_discovery()
        return {"port": self.port, "token": self.token}

    def _write_discovery(self):
        os.makedirs(self.config_dir, exist_ok=True)
        path = discovery_path(self.config_dir)
        payload = {"port": self.port, "token": self.token, "pid": os.getpid(), "api_version": API_VERSION,
                   "started_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")}
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(payload, handle)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass

    def stop(self):
        if not self.running:
            return
        server, self._server = self._server, None
        server.shutdown()
        server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=5)
        try:
            path = discovery_path(self.config_dir)
            with open(path, encoding="utf-8") as handle:
                if json.load(handle).get("token") == self.token:
                    os.remove(path)
        except (OSError, ValueError):
            pass
        self.port = self.token = self._thread = None
