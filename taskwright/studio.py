"""A loopback-only editor for a local directory of cases."""

import io
import json
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .core import (
    TaskError, export_task, fields, find_cut, fingerprint, json_bytes, load, new_case,
    review, status, validate,
)
from .store import case_path, write_json

STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
}


def describe(case):
    return {
        "case": case, "etag": fingerprint(case),
        "cuts": {cut["id"]: status(case, cut) for cut in case["cuts"]},
    }


class Studio(ThreadingHTTPServer):
    def __init__(self, root, port):
        super().__init__(("127.0.0.1", port), Handler)
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.host = f"127.0.0.1:{self.server_port}"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def respond(self, body, content_type, code=HTTPStatus.OK, download=None):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        if download:
            self.send_header("Content-Disposition", f'attachment; filename="{download}"')
        self.end_headers()
        self.wfile.write(body)

    def reply(self, value, code=HTTPStatus.OK):
        self.respond(json_bytes(value), "application/json; charset=utf-8", code)

    def authorize(self):
        origin = self.headers.get("Origin")
        if self.headers.get("Host") != self.server.host or origin not in {None, f"http://{self.server.host}"}:
            self.reply({"error": "Open Studio using its printed loopback URL."}, HTTPStatus.FORBIDDEN)
            return False
        return True

    def read_body(self):
        if self.headers.get_content_type() != "application/json":
            raise TaskError("Use an application/json request body.")
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 8 * 1024 * 1024:
                raise ValueError
            return json.loads(self.rfile.read(size))
        except (ValueError, UnicodeError) as error:
            raise TaskError("Send a valid JSON request under 8 MiB.") from error

    def case_file(self, identifier):
        path = case_path(self.server.root, identifier)
        if path.is_symlink():
            raise TaskError("Studio case files must be regular files in the case directory.")
        return path

    def read_case(self, identifier):
        case = load(self.case_file(identifier))
        if case["id"] != identifier:
            raise TaskError("The filename must match the case ID.")
        return case

    def do_GET(self):
        if not self.authorize():
            return
        route = urlsplit(self.path)
        try:
            if route.path in STATIC:
                name, content_type = STATIC[route.path]
                self.respond(files("taskwright").joinpath("static", name).read_bytes(), content_type)
            elif route.path == "/api/cases":
                listing = []
                for path in sorted(self.server.root.glob("*.json")):
                    try:
                        case = self.read_case(path.stem)
                        listing.append({key: case[key] for key in ("id", "title", "domain")})
                    except (OSError, TaskError) as error:
                        listing.append({"id": path.stem, "error": str(error)})
                self.reply({"cases": listing})
            elif route.path.startswith("/api/cases/"):
                identifier = route.path.removeprefix("/api/cases/")
                case = self.read_case(identifier)
                query = parse_qs(route.query)
                if "export" in query:
                    cut = find_cut(case, query["export"][0])
                    bundle = io.BytesIO()
                    export_task(case, cut, bundle)
                    self.respond(bundle.getvalue(), "application/zip", download=f"{identifier}-{cut['id']}.zip")
                else:
                    self.reply(describe(case))
            else:
                self.reply({"error": "Page not found."}, HTTPStatus.NOT_FOUND)
        except FileNotFoundError:
            self.reply({"error": "Case file not found."}, HTTPStatus.NOT_FOUND)
        except (OSError, ValueError) as error:
            self.reply({"error": str(error)}, HTTPStatus.BAD_REQUEST)

    def mutate(self, path, body):
        if path == "/api/cases":
            fields(body, {"id": str, "title": str, "domain": str}, "request")
            case = new_case(body["id"], body["title"], body["domain"])
            write_json(self.case_file(case["id"]), case)
            return describe(case)
        if not path.startswith("/api/cases/"):
            raise TaskError("Unknown case route.")
        pieces = path.removeprefix("/api/cases/").split("/")
        if len(pieces) > 2 or (len(pieces) == 2 and pieces[1] != "review"):
            raise TaskError("Unknown case route.")
        identifier = pieces[0]
        existing = self.read_case(identifier)
        if len(pieces) == 1:
            fields(body, {"case": dict, "etag": str}, "request")
        else:
            fields(body, {"cut": str, "decision": str, "reviewer": str, "notes": str, "etag": str}, "request")
        if fingerprint(existing) != body["etag"]:
            return None

        if len(pieces) == 1:
            case = validate(body["case"])
            if case["id"] != identifier:
                raise TaskError("The case ID is fixed after creation.")
            old_reviews = {cut["id"]: cut.get("review") for cut in existing["cuts"]}
            for cut in case["cuts"]:
                cut.pop("review", None)
                previous_review = old_reviews.get(cut["id"])
                if previous_review:
                    cut["review"] = previous_review
        else:
            case = existing
            cut = find_cut(case, body["cut"])
            review(case, cut, body["decision"], body["reviewer"], body["notes"])
        write_json(self.case_file(identifier), case, overwrite=True)
        return describe(case)

    def do_POST(self):
        if not self.authorize():
            return
        try:
            body = self.read_body()
            with self.server.lock:
                result = self.mutate(urlsplit(self.path).path, body)
            if result is None:
                self.reply({"error": "This case changed on disk. Reload it before saving."}, HTTPStatus.CONFLICT)
            else:
                self.reply(result)
        except FileNotFoundError:
            self.reply({"error": "Case file not found."}, HTTPStatus.NOT_FOUND)
        except (OSError, ValueError) as error:
            self.reply({"error": str(error)}, HTTPStatus.BAD_REQUEST)


def serve(root, port):
    with Studio(root, port) as server:
        print(f"Taskwright Studio is running at http://{server.host}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
