#!/usr/bin/env python3
"""Tiny stdlib reverse proxy — the demo load balancer.

Listens on 127.0.0.1:8100, round-robins GETs over the healthy frontend
replicas (8101-8103), health-checking each every 2 s. Also the place
where load shedding happens (state shed_pct: only that percent of
requests are forwarded; the rest get a fast 503 — Ch 14 recovery).

Exposes /healthz and /metrics (proxy_requests_total, proxy_backend_up).
Stdlib only.

Usage: python3 proxy.py --port 8100 --state state.json --log logs/proxy.log
"""
import argparse
import json
import os
import random
import threading
import time
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BACKENDS = [8101, 8102, 8103]

DEFAULT_STATE = {"shed_pct": 100, "down": [],
                 "backends": [8101, 8102, 8103]}  # live list; the
                 # control surface may add a 4th replica (Ch 4)


def load_state(path):
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        out = dict(DEFAULT_STATE)
        out.update(data)
        return out
    except Exception:
        return dict(DEFAULT_STATE)


class Proxy:
    def __init__(self, args):
        self.args = args
        self.lock = threading.Lock()
        self.healthy = {p: False for p in BACKENDS}
        self.backends = list(BACKENDS)  # live list, re-read from state
        self.rr = 0
        self.counts = {}  # status -> int
        self.in_flight = 0
        self.started = time.time()
        self.log_fh = open(args.log, "a", encoding="utf-8", buffering=1)
        threading.Thread(target=self._health_loop, daemon=True).start()

    def _health_loop(self):
        while True:
            # Backends are live: the control surface may add a replica
            # (Ch 4 control loop) or remove one; re-read each round.
            try:
                wanted = load_state(self.args.state).get("backends") or BACKENDS
                wanted = [int(p) for p in wanted if 8100 < int(p) < 8200]
                if wanted:
                    with self.lock:
                        self.backends = list(wanted)
                        for p in wanted:
                            self.healthy.setdefault(p, False)
            except Exception:
                pass
            for port in list(self.backends):
                ok = False
                try:
                    with urllib.request.urlopen(
                            f"http://127.0.0.1:{port}/healthz",
                            timeout=1) as resp:
                        ok = resp.status == 200
                except Exception:
                    ok = False
                with self.lock:
                    self.healthy[port] = ok
            time.sleep(2)

    def pick(self):
        with self.lock:
            healthy = [p for p in self.backends if self.healthy[p]]
            if not healthy:
                return None
            self.rr = (self.rr + 1) % len(healthy)
            return healthy[self.rr]

    def log(self, trace_id, path, status, backend, latency_ms):
        try:
            self.log_fh.write(
                f"{time.strftime('%Y-%m-%dT%H:%M:%S')} trace={trace_id} "
                f"GET {path} {status} backend={backend} {latency_ms:.1f}ms\n")
        except Exception:
            pass


def make_handler(px):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def _send(self, status, body, ctype="text/plain"):
            data = body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def do_GET(self):
            trace_id = self.headers.get("X-Trace-Id") or uuid.uuid4().hex[:12]
            started = time.time()
            with px.lock:
                px.in_flight += 1
            status, backend = 200, "-"
            try:
                if self.path == "/healthz":
                    self._send(200, "ok\n")
                    return
                if self.path == "/metrics":
                    self._send(200, self._metrics())
                    return
                state = load_state(px.args.state)
                if random.random() * 100 >= float(state.get("shed_pct", 100)):
                    self._send(503, "503 load shed by demo load balancer "
                                    "(shed_pct limit)\n")
                    status = 503
                    return
                backend = px.pick()
                if backend is None:
                    self._send(503, "503 no healthy backends\n")
                    status = 503
                    return
                url = f"http://127.0.0.1:{backend}{self.path}"
                req = urllib.request.Request(
                    url, headers={"X-Trace-Id": trace_id},
                    method="GET")
                try:
                    with urllib.request.urlopen(req, timeout=10) as resp:
                        body = resp.read()
                        status = resp.status
                        ctype = resp.headers.get("Content-Type",
                                                 "text/html; charset=utf-8")
                except urllib.error.HTTPError as exc:
                    body = exc.read()
                    status = exc.code
                    ctype = exc.headers.get("Content-Type",
                                            "text/plain")
                except Exception as exc:
                    body = f"502 backend {backend} unreachable: {exc}\n".encode()
                    status = 502
                    ctype = "text/plain"
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("X-Backend", str(backend))
                self.end_headers()
                try:
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError):
                    pass
            finally:
                with px.lock:
                    px.in_flight -= 1
                    px.counts[status] = px.counts.get(status, 0) + 1
                px.log(trace_id, self.path, status, backend,
                       (time.time() - started) * 1000)

        def _metrics(self):
            with px.lock:
                counts = dict(px.counts)
                healthy = dict(px.healthy)
                backends = list(px.backends)
                in_flight = px.in_flight
            out = ["# HELP proxy_requests_total Requests through the proxy",
                   "# TYPE proxy_requests_total counter"]
            for st, v in sorted(counts.items()):
                out.append(f'proxy_requests_total{{status="{st}"}} {v}')
            out.append("# HELP proxy_backend_up Replica healthy (1) or not (0)")
            out.append("# TYPE proxy_backend_up gauge")
            for p in backends:
                out.append(f'proxy_backend_up{{backend="{p}"}} '
                           f"{1 if healthy.get(p) else 0}")
            out.append("# HELP proxy_in_flight_requests Requests in flight")
            out.append("# TYPE proxy_in_flight_requests gauge")
            out.append(f"proxy_in_flight_requests {in_flight}")
            return "\n".join(out) + "\n"

    return Handler


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8100)
    ap.add_argument("--state", required=True)
    ap.add_argument("--log", required=True)
    args = ap.parse_args()
    px = Proxy(args)
    server = ThreadingHTTPServer(("127.0.0.1", args.port),
                                 make_handler(px))
    server.daemon_threads = True
    print(f"proxy :{args.port} -> {BACKENDS}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
