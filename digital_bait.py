#!/usr/bin/env python3
"""
DIGITAL BAIT – Local deception and honeytoken lab.
Creates synthetic decoy files, monitors their integrity, and provides
localhost-only HTTP canary URLs for safe testing.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import secrets
import sys
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent
BAIT_DIR = ROOT / "bait"
STATE_DIR = ROOT / "state"
BASELINE_FILE = STATE_DIR / "baseline.json"
EVENT_FILE = STATE_DIR / "events.jsonl"
CONFIG_FILE = STATE_DIR / "canaries.json"

SAMPLE_FILES = {
    "Finance/quarterly_budget_draft.txt": """INTERNAL DEMO DOCUMENT — SYNTHETIC DATA ONLY
Department: Example Operations
Draft budget: 125000 demo credits
Review note: This file is a harmless decoy for the DIGITAL BAIT lab.
""",
    "Engineering/service_notes.txt": """INTERNAL DEMO NOTES — NOT REAL CREDENTIALS
Service: demo-inventory
Owner: example-team
API_TOKEN=DEMO_ONLY_NOT_A_REAL_TOKEN_12345
This synthetic token must never be used for a real service.
""",
    "HR/employee_contact_sample.csv": """name,email,phone
Alex Example,alex@example.invalid,000-000-0000
Taylor Sample,taylor@example.invalid,000-000-0001
""",
    "README_DECOY.txt": """DIGITAL BAIT DECOY FILE
This file contains fictional information for a local cybersecurity exercise.
No real passwords, personal data, or credentials are stored here.
"""
}

def utc_now():
    return datetime.now(timezone.utc).isoformat()

def sha256(path: Path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()

def log_event(event_type, target, detail):
    STATE_DIR.mkdir(exist_ok=True)
    item = {"timestamp": utc_now(), "event": event_type,
            "target": str(target), "detail": detail}
    with EVENT_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(item) + "\n")
    print(f"[{item['timestamp']}] {event_type}: {target} — {detail}")

def snapshot():
    result = {}
    if not BAIT_DIR.exists():
        return result
    for path in sorted(BAIT_DIR.rglob("*")):
        if path.is_file():
            rel = str(path.relative_to(BAIT_DIR))
            try:
                st = path.stat()
                result[rel] = {"sha256": sha256(path), "size": st.st_size}
            except OSError as exc:
                result[rel] = {"error": str(exc)}
    return result

def init_lab():
    if BAIT_DIR.exists() and any(BAIT_DIR.iterdir()):
        print(f"Bait folder already contains content: {BAIT_DIR}")
        print("Move or back up that folder before initializing again.")
        return 1
    for rel, content in SAMPLE_FILES.items():
        path = BAIT_DIR / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    STATE_DIR.mkdir(exist_ok=True)
    baseline = {"created_at": utc_now(), "files": snapshot()}
    BASELINE_FILE.write_text(json.dumps(baseline, indent=2), encoding="utf-8")
    print(f"Created {len(SAMPLE_FILES)} synthetic decoy files in: {BAIT_DIR}")
    print(f"Baseline saved to: {BASELINE_FILE}")
    print("All sample identities and credentials are fictional.")
    return 0

def load_baseline():
    if not BASELINE_FILE.exists():
        raise FileNotFoundError("No baseline found. Run: python digital_bait.py init")
    return json.loads(BASELINE_FILE.read_text(encoding="utf-8"))["files"]

def compare_once():
    old = load_baseline()
    new = snapshot()
    changes = []
    for rel in sorted(set(old) | set(new)):
        if rel not in old:
            changes.append(("DECOY_ADDED", rel, "A new file appeared in the bait folder."))
        elif rel not in new:
            changes.append(("DECOY_MISSING", rel, "A baseline decoy file is missing."))
        elif old[rel].get("sha256") != new[rel].get("sha256"):
            changes.append(("DECOY_CHANGED", rel, "File content or bytes differ from baseline."))
    for event, rel, detail in changes:
        log_event(event, rel, detail)
    if not changes:
        print("No changes detected in the bait folder.")
    return changes

def watch(interval):
    print(f"Watching {BAIT_DIR} every {interval:g} seconds. Press Ctrl+C to stop.")
    print("This detects additions, removals, and content changes—not file reads.")
    previous = snapshot()
    try:
        while True:
            time.sleep(interval)
            current = snapshot()
            for rel in sorted(set(previous) | set(current)):
                if rel not in previous:
                    log_event("DECOY_ADDED", rel, "A new file appeared.")
                elif rel not in current:
                    log_event("DECOY_MISSING", rel, "A monitored file disappeared.")
                elif previous[rel].get("sha256") != current[rel].get("sha256"):
                    log_event("DECOY_CHANGED", rel, "Monitored file content changed.")
            previous = current
    except KeyboardInterrupt:
        print("\nMonitoring stopped.")

def make_canary():
    STATE_DIR.mkdir(exist_ok=True)
    config = json.loads(CONFIG_FILE.read_text()) if CONFIG_FILE.exists() else {}
    token = secrets.token_urlsafe(18)
    config[token] = {"created_at": utc_now(), "label": f"Canary {len(config)+1}"}
    CONFIG_FILE.write_text(json.dumps(config, indent=2), encoding="utf-8")
    print("Local-only canary URL:")
    print(f"http://127.0.0.1:8765/c/{token}")
    print("Requests to this URL are logged while the local server is running.")
    print("Do not place real credentials or private data in a canary.")

def serve_canaries():
    if not CONFIG_FILE.exists():
        CONFIG_FILE.write_text("{}", encoding="utf-8")
    config = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = urlparse(self.path).path.strip("/")
            parts = path.split("/")
            if len(parts) == 2 and parts[0] == "c" and parts[1] in config:
                item = config[parts[1]]
                log_event("CANARY_TRIGGERED", item.get("label", parts[1]),
                          "A request reached a local canary URL.")
                body = b"Canary recorded. This is a controlled DIGITAL BAIT exercise.\n"
                self.send_response(200)
            else:
                body = b"Not found.\n"
                self.send_response(404)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 8765), Handler)
    print("Canary server listening on http://127.0.0.1:8765 (localhost only).")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nCanary server stopped.")
    finally:
        server.server_close()

def report():
    STATE_DIR.mkdir(exist_ok=True)
    events = []
    if EVENT_FILE.exists():
        for line in EVENT_FILE.read_text(encoding="utf-8").splitlines():
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    out = ROOT / "digital_bait_report.html"
    rows = "".join(
        "<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>".format(
            e["timestamp"], e["event"], e["target"], e["detail"]
        ) for e in events
    ) or '<tr><td colspan="4">No events recorded yet.</td></tr>'
    # Escape event values before embedding in HTML.
    from html import escape
    safe_rows = "".join(
        "<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>".format(
            *(escape(str(e.get(k, ""))) for k in ("timestamp", "event", "target", "detail"))
        ) for e in events
    ) or '<tr><td colspan="4">No events recorded yet.</td></tr>'
    page = """<!doctype html><html lang="en"><meta charset="utf-8">
<title>DIGITAL BAIT Event Report</title><style>
body{font:15px system-ui;max-width:1050px;margin:36px auto;padding:0 18px;color:#20242b}
table{width:100%;border-collapse:collapse}th,td{padding:10px;border:1px solid #ddd;text-align:left}
th{background:#f2f4f7}p{color:#555}
</style><h1>DIGITAL BAIT – Event Report</h1>
<p>Local deception-lab event log. Events are indicators for investigation, not proof of malicious intent.</p>
<table><thead><tr><th>Timestamp (UTC)</th><th>Event</th><th>Target</th><th>Detail</th></tr></thead>
<tbody>""" + safe_rows + "</tbody></table></html>"
    out.write_text(page, encoding="utf-8")
    print(f"Report written to: {out}")

def main():
    parser = argparse.ArgumentParser(description="Local decoy-file and canary deception lab.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init", help="Create synthetic decoy files and baseline")
    sub.add_parser("check", help="Compare current decoys to baseline once")
    w = sub.add_parser("watch", help="Poll decoy folder for changes")
    w.add_argument("--interval", type=float, default=2.0)
    sub.add_parser("canary-create", help="Create a random local canary URL")
    sub.add_parser("canary-serve", help="Start localhost-only canary server")
    sub.add_parser("report", help="Generate an HTML event report")
    args = parser.parse_args()
    try:
        if args.command == "init":
            return init_lab()
        if args.command == "check":
            compare_once()
        elif args.command == "watch":
            if args.interval < 0.5:
                parser.error("--interval must be at least 0.5 seconds")
            if not BASELINE_FILE.exists():
                raise FileNotFoundError("Run init first.")
            watch(args.interval)
        elif args.command == "canary-create":
            make_canary()
        elif args.command == "canary-serve":
            serve_canaries()
        elif args.command == "report":
            report()
    except (OSError, ValueError, FileNotFoundError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
