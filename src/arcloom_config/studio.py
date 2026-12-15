"""Loopback-only Studio. The launcher chooses one role, never the browser."""

from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
import json
from pathlib import Path
import secrets
import webbrowser
from uuid import uuid4

from arcloom.contracts import Task

from . import _unique
from .catalog import canonical, digest
from .releases import Conflict


_FIELDS = {
    "state": set(), "import": {"text"}, "run": {"request"}, "trial": {"definition", "request"},
    "preview": {"definition"}, "propose": {"parent", "definition"}, "optimize": {"parent"},
    "publish": {"review", "approval"}, "restore": {"parent", "target", "approval"},
}
_ALLOWED = {
    "user": set(), "builder": {"import", "trial", "preview", "propose", "optimize"},
    "publisher": {"publish", "restore"},
}
_ASSETS = {"/": ("studio.html", "text/html; charset=utf-8"),
           "/studio.css": ("studio.css", "text/css; charset=utf-8"),
           "/studio.js": ("studio.js", "text/javascript; charset=utf-8"),
           "/arcloom.png": ("arcloom.png", "image/png")}


class Workspace:
    """Application adapter for one operator. No client may edit its authority or grader."""

    def __init__(self, releases, *, role, title, example):
        if role not in _ALLOWED:
            raise ValueError("Unknown Studio role")
        self.releases = releases
        self.role, self.title, self.example = role, title, example

    def handle(self, payload):
        if type(payload) is not dict or type(payload.get("action")) is not str:
            raise ValueError("Expected an action")
        action = payload["action"]
        if action not in {"state", "run"} | _ALLOWED[self.role]:
            raise PermissionError("Role cannot perform this action")
        if set(payload) != {"action"} | _FIELDS[action]:
            raise ValueError("Unexpected request fields")
        service = self.releases
        if action == "state":
            if self.role == "user":
                current = service.current()
                data = {"generation": current["generation"]}
            else:
                data = service.state()
                data["catalog"] = service.catalog.describe()
            return dict(data, title=self.title, example=self.example, role=self.role)
        if action in ("run", "trial"):
            request = payload["request"]
            if not isinstance(request, str) or not request.strip() or len(request) > 4000:
                raise ValueError("Expected a nonempty request up to 4000 characters")
            task = Task(uuid4().hex, request)
            events = []

            def trace(event):
                # The visual surface never needs tool arguments, credentials or task history.
                if len(events) < 128:
                    events.append(event.kind)

            if action == "run":
                active, result = service.run(task, trace=trace)
                generation = active["generation"]
            else:
                result = service.trial(payload["definition"], task, trace=trace)
                generation = None
            return dict(generation=generation, status=result.status, answer=result.answer,
                        steps=result.steps, tools=result.tool_calls, dispatches=result.strategy_steps,
                        events=events, run=result.run_id)
        if action == "import":
            return service.catalog.loads(payload["text"])
        if action == "preview":
            plan = service.catalog.preview(payload["definition"])
            return dict(recipe=plan["config_sha256"], definition=digest(payload["definition"]),
                        components=len(plan["selectors"]), packages=len(plan["packages"]))
        if action == "propose":
            row = service.propose(payload["parent"], payload["definition"])
            return {"review": row["id"], "eligible": row["eligible"]}
        if action == "optimize":
            return service.optimize(payload["parent"])

        def approved(receipt):
            return payload["approval"] == receipt

        if action == "publish":
            record = service.publish(payload["review"], approve=approved)
        else:
            record = service.restore(payload["parent"], payload["target"], approve=approved)
        return {"generation": record["generation"]}


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, status, body, mime="application/json; charset=utf-8"):
        if not isinstance(body, bytes):
            body = canonical(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; "
                         "base-uri 'none'; form-action 'none'; object-src 'none'")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path not in _ASSETS:
            return self._send(404, {"error": "not_found"})
        name, mime = _ASSETS[self.path]
        self._send(200, resources.files("arcloom_config").joinpath(name).read_bytes(), mime)

    def do_POST(self):
        origin = self.server.origin
        if (self.path != "/api" or self.headers.get("Host") != origin.split("//")[1]
                or self.headers.get("Origin") != origin
                or not secrets.compare_digest(self.headers.get("X-ArcLoom-Key", "").encode(), self.server.key)):
            return self._send(403, {"error": "forbidden"})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 1 <= size <= 65536 or self.headers.get_content_type() != "application/json":
                raise ValueError("Invalid size or content type")
            payload = json.loads(self.rfile.read(size).decode("utf-8"), object_pairs_hook=_unique)
            result = self.server.workspace.handle(payload)
        except Conflict:
            return self._send(409, {"error": "stale"})
        except PermissionError:
            return self._send(403, {"error": "denied"})
        except (ValueError, TypeError, LookupError, RecursionError):
            return self._send(400, {"error": "invalid"})
        except Exception:
            return self._send(500, {"error": "component_error"})
        self._send(200, result)


class Studio(ThreadingHTTPServer):
    """Use as a context manager. The launch URL is a private, process-local capability."""

    daemon_threads = False

    def __init__(self, workspace, *, port=0):
        self.workspace = workspace
        self.key = secrets.token_urlsafe(32).encode()
        super().__init__(("127.0.0.1", port), _Handler)
        self.origin = f"http://127.0.0.1:{self.server_port}"
        self.url = self.origin + "/#" + self.key.decode()

    def get_request(self):
        conn, address = super().get_request()
        conn.settimeout(15)
        return conn, address


def main(build, *, title="ArcLoom", example=""):
    """Launch a local trusted application with an explicit role, database path and optional browser."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--role", choices=tuple(_ALLOWED), default="user")
    parser.add_argument("--db", type=Path, default=Path("results/studio.sqlite"))
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--open", action="store_true")
    args = parser.parse_args()
    workspace = Workspace(build(args.db), role=args.role, title=title, example=example)
    with Studio(workspace, port=args.port) as server:
        print(f"Private {args.role} URL (do not share): {server.url}", flush=True)
        if args.open:
            webbrowser.open(server.url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
