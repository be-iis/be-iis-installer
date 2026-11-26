#!/usr/bin/env python3
"""Serve a local profile editor, live capture and Prometheus metrics."""
import argparse
from collections import deque
import csv
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
from math import isfinite
from pathlib import Path
import re
import shutil
import signal
from threading import Event, Lock, Thread
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from adc_capture import add_device_options, capture, device_options, discover, output_path, read_profile
from adc_wave import waveform

PROFILE_LIMIT = 65536
PROFILE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
RESULT_NAME = re.compile(r"(?:sim-)?\d{8}T\d{6}Z-[A-Za-z0-9_-]+-[a-f0-9]{8}\.csv")
HTML = Path(__file__).with_name("adc_web.html").read_bytes()


class Workspace:
    def __init__(self, args):
        self.profiles = args.profiles
        self.results = args.results
        self.options = device_options(args)
        self.profiles.mkdir(parents=True, exist_ok=True)
        self.results.mkdir(parents=True, exist_ok=True)
        self.lock = Lock()
        self.stop = Event()
        self.thread = None
        self.status = "idle"
        self.error = None
        self.filename = None
        self.profile = None
        self.rows = deque(maxlen=2400)
        self.latest = {}

    def profile_path(self, name):
        if not isinstance(name, str) or not PROFILE_NAME.fullmatch(name):
            raise ValueError("Profile names must contain 1–64 letters, digits, underscores or hyphens")
        return self.profiles / f"{name}.csv"

    def save_profile(self, name, content):
        path = self.profile_path(name)
        if not isinstance(content, str):
            raise ValueError("Expected CSV text")
        content = content.removeprefix("\ufeff")
        read_profile(io.StringIO(content, newline=""))
        temp = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
        try:
            temp.write_text(content, encoding="utf-8")
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)

    def start(self, name, scans, interval):
        if type(scans) is not int or scans < 0:
            raise ValueError("Scans must be a non-negative integer")
        if type(interval) not in (int, float) or not isfinite(interval) or interval < 0.05:
            raise ValueError("Web scan interval must be at least 0.05 seconds")
        with self.profile_path(name).open(encoding="utf-8-sig", newline="") as source:
            channels = read_profile(source)
        with self.lock:
            if self.status in ("running", "stopping"):
                raise ValueError("A capture is already active")
            self.stop.clear()
            path = output_path(self.results, name, self.options["simulate"])
            self.rows.clear()
            self.latest.clear()
            self.status, self.error, self.filename, self.profile = "running", None, path.name, name
            self.thread = Thread(target=self.run, args=(channels, path, scans, interval))
            self.thread.start()

    def run(self, channels, path, scans, interval):
        def store(row):
            with self.lock:
                self.rows.append(row)
                self.latest[row["slot"], row["channel"]] = row

        error = None
        try:
            with path.open("x", encoding="utf-8", newline="") as out:
                capture(channels, out, self.stop, scans, interval, on_row=store, **self.options)
        except (OSError, ValueError, RuntimeError, ImportError) as exc:
            error = str(exc)
        finally:
            with self.lock:
                self.error = error
                self.status = "error" if error else "stopped" if self.stop.is_set() else "complete"

    def request_stop(self):
        with self.lock:
            if self.status == "running":
                self.status = "stopping"
                self.stop.set()

    def snapshot(self):
        with self.lock:
            return dict(status=self.status, error=self.error, file=self.filename,
                        profile=self.profile, simulated=self.options["simulate"],
                        rows=list(self.rows), latest=list(self.latest.values()))

    def metrics(self):
        with self.lock:
            simulated = str(self.options["simulate"]).lower()
            running = int(self.status == "running")
            lines = [
                "# TYPE beiis_adc_capture_running gauge",
                f'beiis_adc_capture_running{{simulated="{simulated}"}} {running}',
                "# TYPE beiis_adc_volts gauge",
                "# TYPE beiis_adc_sample_timestamp_seconds gauge",
            ]
            if running:
                for row in self.latest.values():
                    labels = ",".join(
                        f"{key}={json.dumps(str(value), ensure_ascii=False)}"
                        for key, value in dict(slot=row["slot"], channel=row["channel"],
                                               name=row["name"], profile=self.profile,
                                               simulated=simulated).items()
                    )
                    timestamp = datetime.fromisoformat(row["timestamp_utc"]).timestamp()
                    lines.append(f'beiis_adc_volts{{{labels}}} {row["volts"]}')
                    lines.append(f"beiis_adc_sample_timestamp_seconds{{{labels}}} {timestamp}")
            return "\n".join(lines) + "\n"


class Handler(BaseHTTPRequestHandler):
    def send_value(self, value, mime="application/json; charset=utf-8", status=200):
        if not isinstance(value, bytes):
            value = (json.dumps(value) if mime.startswith("application/json") else value).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(value)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(value)

    def allowed_host(self):
        # Restrict local access to literal loopback names to prevent DNS rebinding.
        port = self.server.server_port
        return self.headers.get("Host") in {f"127.0.0.1:{port}", f"localhost:{port}"}

    def do_GET(self):
        if not self.allowed_host():
            self.send_value({"error": "Use the loopback address"}, status=403)
            return
        workspace = self.server.workspace
        url = urlsplit(self.path)
        query = parse_qs(url.query)
        try:
            if url.path == "/":
                self.send_value(HTML, "text/html; charset=utf-8")
            elif url.path == "/api/profiles":
                self.send_value(sorted(p.stem for p in workspace.profiles.glob("*.csv")
                                       if PROFILE_NAME.fullmatch(p.stem)))
            elif url.path == "/api/profile":
                path = workspace.profile_path(query.get("name", [""])[0])
                self.send_value({"csv": path.read_text(encoding="utf-8-sig")})
            elif url.path == "/api/hats":
                self.send_value(discover())
            elif url.path == "/api/live":
                self.send_value(workspace.snapshot())
            elif url.path == "/api/results":
                self.send_value(sorted((p.name for p in workspace.results.glob("*.csv")
                                        if RESULT_NAME.fullmatch(p.name)), reverse=True))
            elif url.path == "/metrics":
                self.send_value(workspace.metrics(), "text/plain; version=0.0.4; charset=utf-8")
            elif url.path in {"/result", "/waveform"}:
                name = query.get("name", [""])[0]
                if not RESULT_NAME.fullmatch(name):
                    raise ValueError("Invalid result filename")
                path = workspace.results / name
                if url.path == "/waveform":
                    with workspace.lock:
                        if workspace.filename == name and workspace.status in {"running", "stopping"}:
                            raise ValueError("Stop the capture before exporting its waveform")
                    with path.open(encoding="utf-8", newline="") as source:
                        lines = waveform(source)
                        self.send_response(200)
                        self.send_header("Content-Type", "application/octet-stream")
                        self.send_header("Content-Disposition",
                                         f'attachment; filename="{path.stem}.vcd"')
                        self.send_header("X-Content-Type-Options", "nosniff")
                        self.end_headers()
                        for line in lines:
                            self.wfile.write(line.encode("ascii"))
                    return
                with path.open("rb") as source:
                    self.send_response(200)
                    self.send_header("Content-Type", "text/csv; charset=utf-8")
                    self.send_header("Content-Disposition", f'attachment; filename="{name}"')
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.end_headers()
                    shutil.copyfileobj(source, self.wfile)
            else:
                self.send_value({"error": "Not found"}, status=404)
        except FileNotFoundError:
            self.send_value({"error": "File not found"}, status=404)
        except (OSError, ValueError) as exc:
            self.send_value({"error": str(exc)}, status=400)

    def do_POST(self):
        if (not self.allowed_host() or self.headers.get_content_type() != "application/json"
                or self.headers.get("X-ADC-Request") != "1"):
            self.send_value({"error": "Request rejected"}, status=403)
            return
        workspace = self.server.workspace
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= PROFILE_LIMIT:
                raise ValueError("Invalid request size")
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError("Expected a JSON object")
            if self.path == "/api/profile":
                workspace.save_profile(data.get("name"), data.get("csv"))
            elif self.path == "/api/start":
                workspace.start(data.get("name"), data.get("scans"), data.get("interval"))
            elif self.path == "/api/stop":
                workspace.request_stop()
            else:
                self.send_value({"error": "Not found"}, status=404)
                return
            self.send_value({"ok": True})
        except (ValueError, OSError, csv.Error, OverflowError) as exc:
            self.send_value({"error": str(exc)}, status=400)

    def log_message(self, format, *args):
        # Live polling is intentionally kept out of the service journal.
        if self.path not in {"/api/live", "/metrics"}:
            super().log_message(format, *args)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--profiles", type=Path, default=Path("profiles"))
    parser.add_argument("--results", type=Path, default=Path("results"))
    parser.add_argument("--autostart", metavar="PROFILE")
    parser.add_argument("--interval", type=float, default=1.0, help="Autostart interval in seconds")
    add_device_options(parser)
    args = parser.parse_args()
    workspace = Workspace(args)
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        server.workspace = workspace
        stopping = Event()
        server.timeout = 0.5
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, lambda *_: stopping.set())
        if args.autostart:
            workspace.start(args.autostart, 0, args.interval)
        print(f"ADC web interface: http://127.0.0.1:{server.server_port}", flush=True)
        try:
            while not stopping.is_set():
                server.handle_request()
        finally:
            workspace.request_stop()
            if workspace.thread:
                workspace.thread.join()


if __name__ == "__main__":
    main()
