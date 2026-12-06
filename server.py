import argparse
import json
import os
import re
import shutil
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from socketserver import TCPServer
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit

import relate

from graph import ARTWORK_QUERY, DEMO_QUERY, RefitConflict, assess, next_opening, record_refit, rows

APP = Path(__file__).resolve().parent
BUNDLED_STORE = APP / "data" / "mountcheck.rl"
DEFAULT_STORE = APP / "data" / "session.rl"
SEED = APP / "data" / "seed.cypher"
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}
TIME_PATTERN = re.compile(r"([01][0-9]|2[0-3]):([0-5][0-9])")
CASE_PATTERN = re.compile(r"B[0-9]{2}")
MOUNT_PATTERN = re.compile(r"M[0-9]{2}")
SUMMARY_FIELDS = ("id", "status", "kind", "mount_id", "observed", "threshold")


def clock(minutes):
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02d}:{minutes:02d}"


class LoopbackHTTPServer(HTTPServer):
    def server_bind(self):
        # HTTPServer reverse-resolves the bound address, which can stall on macOS.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address


class DemoHandler(BaseHTTPRequestHandler):
    def send_body(self, status, content_type, body, filename=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, status, payload):
        self.send_body(status, "application/json", json.dumps(payload).encode("utf-8"))

    def send_assessment(self, data):
        data["artworks"] = self.server.artworks
        data["store"] = self.server.store_name
        data["loan_summary"] = []
        for artwork in self.server.artworks:
            result = data if artwork["id"] == data["artwork_id"] else assess(
                self.server.connection, data["start"], artwork["id"]
            )
            pick = next((case for case in result["cases"] if case["id"] == result["inventory_pick"]), None)
            inventory = {field: pick[field] for field in SUMMARY_FIELDS} if pick else None
            data["loan_summary"].append({"artwork": artwork["name"], "inventory": inventory})
        data["next_opening"] = next_opening(self.server.connection, data)
        self.send_json(200, data)

    def send_brief(self, data):
        candidate = next((case for case in data["cases"] if case["id"] == data["relate_pick"]), None)
        if candidate is None:
            self.send_json(409, {"error": "No verified case is available for this installation window."})
            return
        receipt = data["receipt"]
        artwork = data["artwork_id"]
        case_id = candidate["id"]
        lines = [
            "MountCheck installation brief · Fictional demo data",
            "",
            f"Artwork: {candidate['artwork']} ({artwork})",
            f"Installation window: {clock(data['start'])}–{clock(data['end'])}",
            f"Recommended case: {case_id} · {candidate['name']} · {candidate['distance']} m",
            f"Loan source: {candidate['source']}",
            f"Loan condition: {candidate['clause']}",
            f"Evidence: {candidate['evidence']}",
        ]
        if candidate["finding"]:
            lines.append(candidate["finding"])
        if candidate["observed"] is not None:
            reading = (f"{candidate['observed']} lux" if candidate["kind"] == "light"
                       else f"Grade {candidate['observed']}")
            lines.append(f"Recorded: {reading}. Required: {candidate['requirement']}.")
        lines.append("Bookings: No overlap in this installation window.")
        if receipt and receipt["destination"] == case_id:
            lines.append(f"Saved refit: {receipt['mount']} · {receipt['source']} → {case_id} · {receipt['id']}")
        lines.extend(["", "Confirm the installed hardware and lender approval on site.", ""])
        filename = f"mountcheck-{artwork}-{case_id}.txt"
        self.send_body(200, "text/plain; charset=utf-8", "\n".join(lines).encode("utf-8"), filename)

    def parse_selection(self, at, artwork):
        if not isinstance(at, str) or not TIME_PATTERN.fullmatch(at) or at > "23:00":
            raise ValueError("Choose one start time between 00:00 and 23:00 (HH:MM).")
        if not any(item["id"] == artwork for item in self.server.artworks):
            raise ValueError("Choose an artwork from this demo.")
        hour, minute = map(int, at.split(":"))
        return hour * 60 + minute, artwork

    def do_GET(self):
        request = urlsplit(self.path)
        if request.path in STATIC:
            filename, content_type = STATIC[request.path]
            self.send_body(200, content_type, (APP / "web" / filename).read_bytes())
            return
        if request.path not in ("/api/assessment", "/api/brief"):
            self.send_json(404, {"error": "This page does not exist."})
            return

        inputs = parse_qs(request.query, keep_blank_values=True)
        times = inputs.get("at", ["14:00"])
        artworks = inputs.get("artwork", ["AD-01"])
        try:
            if len(times) != 1 or len(artworks) != 1:
                raise ValueError("Choose a single artwork and start time.")
            start, artwork = self.parse_selection(times[0], artworks[0])
            data = assess(self.server.connection, start, artwork)
            if request.path == "/api/assessment":
                self.send_assessment(data)
            else:
                self.send_brief(data)
        except ValueError as error:
            self.send_json(400, {"error": str(error)})
        except (relate.Error, RuntimeError) as error:
            self.log_error("Assessment failed: %s", error)
            self.send_json(500, {"error": "Assessment unavailable. Check the server log."})

    def do_POST(self):
        if urlsplit(self.path).path != "/api/refit":
            self.send_json(404, {"error": "This page does not exist."})
            return
        host = self.headers.get("Host")
        origin = self.headers.get("Origin")
        allowed = {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}
        if host not in allowed or (origin is not None and origin != f"http://{host}"):
            self.send_json(403, {"error": "Refits are available only from this local app."})
            return
        if self.headers.get_content_type() != "application/json":
            self.send_json(415, {"error": "Send the refit as JSON."})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 1 <= length <= 4096:
                raise ValueError("Invalid refit request size.")
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict):
                raise ValueError("Send one refit as a JSON object.")
            start, artwork = self.parse_selection(payload.get("at"), payload.get("artwork"))
            source, destination, mount = (payload.get(key) for key in ("source", "destination", "mount"))
            for value, pattern in ((source, CASE_PATTERN), (destination, CASE_PATTERN), (mount, MOUNT_PATTERN)):
                if not isinstance(value, str) or not pattern.fullmatch(value):
                    raise ValueError("Choose a source, destination and mount from the refit options.")
            data = record_refit(self.server.connection, start, artwork, source, destination, mount)
            self.send_assessment(data)
        except (json.JSONDecodeError, UnicodeDecodeError):
            self.send_json(400, {"error": "Invalid refit JSON."})
        except ValueError as error:
            self.send_json(400, {"error": str(error)})
        except RefitConflict as error:
            self.send_json(409, {"error": str(error)})
        except (relate.Error, RuntimeError) as error:
            self.log_error("Refit failed: %s", error)
            self.send_json(500, {"error": "Could not confirm the refit. Recheck the saved assessment."})


def install_store(store, *, seed):
    with TemporaryDirectory(dir=store.parent) as directory:
        staged = Path(directory) / store.name
        if seed:
            with relate.connect(str(staged)) as connection:
                connection.execute(SEED.read_text(encoding="utf-8")).consume()
        else:
            shutil.copyfile(BUNDLED_STORE, staged)
        os.link(staged, store)


def require_demo(connection):
    if not rows(connection, DEMO_QUERY):
        raise RuntimeError("Expected a MountCheck v2 store. Use --init with a new .rl path.")


def reset_store(connection):
    require_demo(connection)
    connection.autocommit = False
    try:
        connection.execute("MATCH (n) DETACH DELETE n").consume()
        connection.execute(SEED.read_text(encoding="utf-8")).consume()
        connection.commit()
    except Exception:
        connection.rollback()
        raise


def main():
    parser = argparse.ArgumentParser(description="Run the local MountCheck demo.")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--port-file", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--store", type=Path, default=DEFAULT_STORE)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--init", action="store_true", help="Build a new single-file store from the seed.")
    action.add_argument("--reset", action="store_true", help="Restore the demo data and discard saved refits.")
    args = parser.parse_args()
    store = args.store.resolve()
    if store.suffix != ".rl":
        parser.error("--store must end in .rl")
    if store == BUNDLED_STORE or (store.exists() and BUNDLED_STORE.exists() and store.samefile(BUNDLED_STORE)):
        parser.error("The bundled store is a template. Use the default session or a separate .rl path.")

    try:
        if args.init:
            install_store(store, seed=True)
            print(f"Created {store}")
            return
        if store == DEFAULT_STORE and not store.exists():
            try:
                install_store(store, seed=False)
            except FileExistsError:
                pass  # Another startup copied the same bundled template.
        if not store.is_file():
            parser.error(f"Store missing: {store}. Run with --init to build it.")
        with relate.connect(str(store)) as connection:
            if args.reset:
                reset_store(connection)
                print(f"Reset {store}")
                return

            require_demo(connection)
            with LoopbackHTTPServer(("127.0.0.1", args.port), DemoHandler) as server:
                server.connection = connection
                server.artworks = rows(connection, ARTWORK_QUERY)
                server.store_name = store.name
                print(f"MountCheck listening at http://{server.server_name}:{server.server_port}", flush=True)
                if args.port_file is not None:
                    with args.port_file.open("x", encoding="ascii") as port_file:
                        print(server.server_port, file=port_file)
                try:
                    server.serve_forever()
                except KeyboardInterrupt:
                    pass
    except (OSError, relate.Error, RuntimeError) as error:
        parser.exit(1, f"MountCheck: {error}\n")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    main()
