#!/usr/bin/env python3
"""Black-box prober (Ch 6, Ch 10) — the book's Prober, as a small local
equivalent.

Curls the PUBLIC url (the load balancer) every 30 s from outside the
service, validates the response body, and records success/failure +
latency as its own time series (data/prober.jsonl). Serves its own
/metrics on 127.0.0.1:8198 so Prometheus scrapes the outside view too.

The point of the prober: it catches failures the white-box metrics
miss — e.g. the load balancer down while every replica reports healthy.

Stdlib only. Usage: python3 prober.py --url http://127.0.0.1:8100/search?q=the \
  --jsonl data/prober.jsonl --latest data/prober-latest.json --port 8198
"""
import argparse
import json
import os
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CHECK_INTERVAL = 30


class Prober:
    def __init__(self, args):
        self.args = args
        self.lock = threading.Lock()
        self.checks_total = {"success": 0, "failure": 0}
        self.last_ok = 0          # 1 success / 0 failure
        self.last_latency = 0.0
        self.last_ts = 0.0
        self.last_status = 0

    def check(self):
        t0 = time.time()
        ok, status = False, 0
        try:
            with urllib.request.urlopen(self.args.url, timeout=5) as resp:
                body = resp.read().decode("utf-8", "replace")
                status = resp.status
                # Body validation: a real search result page.
                ok = status == 200 and ("occurrence" in body
                                        or "Hamlet" in body
                                        or "Macbeth" in body)
        except urllib.error.HTTPError as exc:
            status = exc.code
        except Exception:
            status = 0
        latency = time.time() - t0
        rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
               "ok": ok, "status": status,
               "latency_ms": round(latency * 1000, 1)}
        with self.lock:
            self.checks_total["success" if ok else "failure"] += 1
            self.last_ok = 1 if ok else 0
            self.last_latency = latency
            self.last_ts = t0
            self.last_status = status
        with open(self.args.jsonl, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec) + "\n")
        tmp = self.args.latest + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(rec, fh)
        os.replace(tmp, self.args.latest)
        print(f"prober: ok={ok} status={status} "
              f"{rec['latency_ms']}ms", flush=True)

    def metrics_text(self):
        with self.lock:
            out = ["# HELP prober_checks_total Black-box checks by result",
                   "# TYPE prober_checks_total counter",
                   f'prober_checks_total{{result="success"}} '
                   f"{self.checks_total['success']}",
                   f'prober_checks_total{{result="failure"}} '
                   f"{self.checks_total['failure']}",
                   "# HELP prober_check_success 1 if last check passed",
                   "# TYPE prober_check_success gauge",
                   f"prober_check_success {self.last_ok}",
                   "# HELP prober_check_latency_seconds Last check latency",
                   "# TYPE prober_check_latency_seconds gauge",
                   f"prober_check_latency_seconds {self.last_latency:.3f}",
                   "# HELP prober_last_check_timestamp Unix time of last check",
                   "# TYPE prober_last_check_timestamp gauge",
                   f"prober_last_check_timestamp {self.last_ts:.0f}"]
            return "\n".join(out) + "\n"

    def run(self):
        while True:
            self.check()
            time.sleep(CHECK_INTERVAL)


def make_handler(prober):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path == "/metrics":
                body = prober.metrics_text().encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/healthz":
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"ok")
            else:
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()

    return Handler


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8100/search?q=the")
    ap.add_argument("--jsonl", required=True)
    ap.add_argument("--latest", required=True)
    ap.add_argument("--port", type=int, default=8198)
    args = ap.parse_args()
    prober = Prober(args)
    threading.Thread(target=prober.run, daemon=True).start()
    server = ThreadingHTTPServer(("127.0.0.1", args.port),
                                 make_handler(prober))
    print(f"prober :{args.port} checking {args.url} every "
          f"{CHECK_INTERVAL}s", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
