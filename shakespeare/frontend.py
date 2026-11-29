#!/usr/bin/env python3
"""Shakespeare search frontend — one replica of the demo service.

Serves:
  /               search page (real results from the index)
  /search?q=<word>  real results
  /healthz        liveness
  /varz           Borgmon-style plain-text counters: `http_requests 37`
  /metrics        Prometheus text format
  /debug/state    recent requests + latency/error histograms (Ch 12 "expose state")

Stdlib only. State (failure injection, flags) is read from the shared
demo/state.json and config/flags.json files, re-read on every request
(cached 0.25 s), so the control surface can change the service live.

Usage: python3 frontend.py --port 8101 --index data/index.json \
         --state state.json --flags config/flags.json \
         --version-file VERSION --log logs/frontend-8101.log
"""
import argparse
import html
import json
import os
import random
import re
import resource
import sys
import threading
import time
import uuid
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

BUCKETS = [0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30]

DEFAULT_STATE = {
    "slow_ms": 0, "slow_pct": 0, "slow_ports": [], "fail": False,
    "hang_pct": 0, "degraded": False, "shed_pct": 100,
    "traffic_qps": 8, "retries": "OFF", "down": [],
}

_state_cache = {"ts": 0.0, "data": dict(DEFAULT_STATE)}
_flags_cache = {"ts": 0.0, "data": {"mode": "good"}}
_state_lock = threading.Lock()


def load_json_file(path, default):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return default


def get_state(state_path):
    now = time.time()
    if now - _state_cache["ts"] < 0.25:
        return _state_cache["data"]
    with _state_lock:
        data = dict(DEFAULT_STATE)
        data.update(load_json_file(state_path, {}))
        _state_cache["data"] = data
        _state_cache["ts"] = now
        return data


def get_flags(flags_path):
    now = time.time()
    if now - _flags_cache["ts"] < 0.25:
        return _flags_cache["data"]
    with _flags_lock:
        data = load_json_file(flags_path, {"mode": "good"})
        _flags_cache["data"] = data
        _flags_cache["ts"] = now
        return data


_flags_lock = threading.Lock()


class Metrics:
    def __init__(self):
        self.lock = threading.Lock()
        self.counts = {}            # (endpoint, status) -> int
        self.lat_samples = {}       # endpoint -> deque of seconds (<=500)
        self.bucket_counts = {}     # (endpoint, le) -> int
        self.lat_sum = {}           # endpoint -> float seconds
        self.in_flight = 0
        self.recent = deque(maxlen=50)  # dicts
        self.started = time.time()

    def begin(self):
        with self.lock:
            self.in_flight += 1

    def end(self, endpoint, status, latency, trace_id, path):
        with self.lock:
            self.in_flight -= 1
            key = (endpoint, str(status))
            self.counts[key] = self.counts.get(key, 0) + 1
            self.lat_sum[endpoint] = self.lat_sum.get(endpoint, 0.0) + latency
            samples = self.lat_samples.setdefault(endpoint, deque(maxlen=500))
            samples.append(latency)
            for le in BUCKETS:
                if latency <= le:
                    bk = (endpoint, le)
                    self.bucket_counts[bk] = self.bucket_counts.get(bk, 0) + 1
            self.recent.append({
                "ts": time.strftime("%H:%M:%S"),
                "trace_id": trace_id, "path": path,
                "status": status, "latency_ms": round(latency * 1000, 1),
            })

    def total(self, status=None):
        with self.lock:
            return sum(v for (e, s), v in self.counts.items()
                       if status is None or s == str(status))

    def snapshot(self):
        with self.lock:
            return {
                "counts": dict(self.counts),
                "lat_sum": dict(self.lat_sum),
                "bucket_counts": {(e, str(le)): v
                                  for (e, le), v in self.bucket_counts.items()},
                "in_flight": self.in_flight,
                "uptime_s": round(time.time() - self.started, 1),
                "recent": list(self.recent),
                "lat_samples": {e: sorted(s) for e, s in self.lat_samples.items()},
            }


def percentile(sorted_samples, pct):
    if not sorted_samples:
        return None
    idx = min(len(sorted_samples) - 1, int(pct / 100.0 * len(sorted_samples)))
    return round(sorted_samples[idx] * 1000, 1)


# DEAD CODE — Ch 9 demo ("delete dead code", negative lines of code).
# Nothing calls this. It is deleted on camera in Chapter 9; it stays in
# git history so the deletion is reversible. Do not call it.
def _unused_legacy_lookup(word, index):
    results = []
    for w in list(index.keys()):
        for _ in range(3):
            if w == word:
                results.append(index[w])
    return results


class Frontend:
    def __init__(self, args):
        self.args = args
        self.port = args.port
        with open(args.index, encoding="utf-8") as fh:
            data = json.load(fh)
        self.words = data["words"]
        self.meta = data["meta"]
        self.source = load_json_file(
            os.path.join(os.path.dirname(args.index), "SOURCE.txt"), {})
        if isinstance(self.source, dict):
            self.source_label = self.source.get("label", "Shakespeare text")
        else:
            self.source_label = "Shakespeare text"
        self.version = "dev"
        try:
            with open(args.version_file, encoding="utf-8") as fh:
                self.version = fh.read().strip()
        except Exception:
            pass
        self.metrics = Metrics()
        self.log_fh = open(args.log, "a", encoding="utf-8", buffering=1)

    def log(self, trace_id, method, path, status, latency_ms):
        try:
            self.log_fh.write(
                f"{time.strftime('%Y-%m-%dT%H:%M:%S')} trace={trace_id} "
                f"{method} {path} {status} {latency_ms:.1f}ms\n")
        except Exception:
            pass

    def cpu_seconds(self):
        ru = resource.getrusage(resource.RUSAGE_SELF)
        return ru.ru_utime + ru.ru_stime

    def host_stats(self):
        try:
            load1, _, _ = os.getloadavg()
        except Exception:
            load1 = 0.0
        mem_total = mem_avail = 0
        try:
            with open("/proc/meminfo", encoding="utf-8") as fh:
                for line in fh:
                    if line.startswith("MemTotal:"):
                        mem_total = int(line.split()[1])
                    elif line.startswith("MemAvailable:"):
                        mem_avail = int(line.split()[1])
        except Exception:
            pass
        mem_used_pct = 0.0
        if mem_total:
            mem_used_pct = round(100.0 * (mem_total - mem_avail) / mem_total, 1)
        return load1, mem_used_pct


def make_handler(svc):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def _send(self, status, body, ctype="text/html; charset=utf-8"):
            data = body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def _endpoint(self, path):
            if path == "/":
                return "/"
            if path.startswith("/search"):
                return "/search"
            return path

        def do_GET(self):
            trace_id = self.headers.get("X-Trace-Id") or uuid.uuid4().hex[:12]
            started = time.time()
            svc.metrics.begin()
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)
            status = 200
            try:
                state = get_state(svc.args.state)
                flags = get_flags(svc.args.flags)
                # Bad config: the service fails on the next real request
                # and exits — the supervisor restarts it, so this is a
                # real crash loop (Ch 12 change-induced incident).
                if flags.get("mode") == "broken" and path in ("/", "/search"):
                    self._send(500, "500 bad config: flags mode=broken\n",
                               "text/plain")
                    threading.Timer(0.2, lambda: os._exit(1)).start()
                    status = 500
                    return
                if path == "/healthz":
                    self._send(200, "ok\n", "text/plain")
                elif path == "/varz":
                    self._send(200, self._varz(), "text/plain")
                elif path == "/metrics":
                    self._send(200, self._metrics(), "text/plain")
                elif path == "/debug/state":
                    self._send(200, self._debug_state(),
                               "application/json")
                elif path == "/":
                    self._send(200, self._home())
                elif path == "/search":
                    # Failure injection, applied in order.
                    if state.get("fail"):
                        self._send(500, self._error_page(
                            "search failed: injected failure (demo harness)"),
                            "text/html; charset=utf-8")
                        status = 500
                        return
                    if random.random() * 100 < float(state.get("hang_pct", 0)):
                        time.sleep(20)  # never completes inside a deadline
                        self._send(503, "503 hung request timed out\n",
                                   "text/plain")
                        status = 503
                        return
                    slow = False
                    if self.server.server_port in state.get("slow_ports", []):
                        slow = True
                    elif random.random() * 100 < float(state.get("slow_pct", 0)):
                        slow = True
                    if slow and state.get("slow_ms"):
                        time.sleep(float(state["slow_ms"]) / 1000.0)
                    q = (qs.get("q") or [""])[0].strip().lower()
                    self._send(200, self._search(q, state.get("degraded")))
                else:
                    self._send(404, "404 not found\n", "text/plain")
                    status = 404
            except (BrokenPipeError, ConnectionResetError):
                status = 499
            except Exception as exc:  # never crash on a bad request
                try:
                    self._send(500, f"500 {html.escape(str(exc))}\n",
                               "text/plain")
                except Exception:
                    pass
                status = 500
            finally:
                latency = time.time() - started
                svc.metrics.end(self._endpoint(path), status, latency,
                                trace_id, self.path)
                svc.log(trace_id, "GET", self.path, status, latency * 1000)

        # -- pages ------------------------------------------------------
        def _page(self, title, body):
            return (f"<!DOCTYPE html><html><head><meta charset='utf-8'>"
                    f"<title>{html.escape(title)}</title><style>"
                    f"body{{background:#0D1117;color:#E6EDF3;"
                    f"font-family:system-ui,sans-serif;max-width:900px;"
                    f"margin:40px auto;padding:0 20px}}"
                    f"a{{color:#C8F560}} h1{{color:#C8F560}}"
                    f"input,button{{font-size:18px;padding:10px}}"
                    f"input{{width:60%;background:#161B22;color:#E6EDF3;"
                    f"border:1px solid #30363D}}"
                    f"button{{background:#C8F560;color:#0D1117;border:0;"
                    f"cursor:pointer}} .loc{{color:#8B949E;font-size:14px}}"
                    f".tag{{display:inline-block;border:1px solid #C8F560;"
                    f"color:#C8F560;padding:2px 8px;border-radius:12px;"
                    f"font-size:13px}} .err{{color:#FF7B72}}"
                    f"</style></head><body>{body}</body></html>")

        def _home(self):
            meta = svc.meta
            body = (f"<h1>Shakespeare Search</h1>"
                    f"<p><span class='tag'>{html.escape(svc.source_label)}"
                    f"</span> &nbsp; <span class='tag'>replica :{svc.port}"
                    f"</span> &nbsp; <span class='tag'>v{html.escape(svc.version)}"
                    f"</span></p>"
                    f"<p>Find where a word is used throughout Shakespeare's "
                    f"works. {meta['distinct_words']} distinct words indexed "
                    f"from {len(meta['plays'])} plays.</p>"
                    f"<form action='/search' method='get'>"
                    f"<input name='q' placeholder='try: to be' autofocus>"
                    f" <button type='submit'>Search</button></form>"
                    f"<p class='loc'>Plays indexed: "
                    f"{html.escape(', '.join(meta['plays']))}</p>"
                    f"<p class='loc'>Demo service for the Dibya Debugs SRE "
                    f"guide — 3 replicas behind a load balancer on :8100. "
                    f"Endpoints: /healthz /varz /metrics /debug/state</p>")
            return self._page("Shakespeare Search", body)

        def _search(self, q, degraded):
            if not q:
                return self._page("Search", "<h1>Search</h1><p>No word given. "
                                            "<a href='/'>Back</a></p>")
            occ = svc.words.get(q, [])
            rows = []
            for play, act, scene, line_no, text in occ[:25]:
                loc = f"{play} — Act {act or '?'} Scene {scene or '?'} line {line_no}"
                if degraded:
                    rows.append(f"<li><span class='loc'>{html.escape(loc)}"
                                f"</span></li>")
                else:
                    rows.append(f"<li>{html.escape(text)}<br>"
                                f"<span class='loc'>{html.escape(loc)}"
                                f"</span></li>")
            extra = "" if degraded else ""
            body = (f"<h1>“{html.escape(q)}”</h1>"
                    f"<p>{len(occ)} occurrence(s) found"
                    f"{' — degraded mode: context lines shed under load' if degraded else ''}.</p>"
                    f"<ul>{''.join(rows)}</ul>{extra}"
                    f"<p><a href='/'>New search</a></p>")
            return self._page(f"Search: {q}", body)

        def _error_page(self, msg):
            return self._page("Error",
                              f"<h1 class='err'>Search failed</h1>"
                              f"<p class='err'>{html.escape(msg)}</p>"
                              f"<p><a href='/'>Back</a></p>")

        def _varz(self):
            snap = svc.metrics.snapshot()
            total = sum(snap["counts"].values())
            errors = sum(v for (e, s), v in snap["counts"].items()
                         if s.startswith("5"))
            lines = [
                f"http_requests {total}",
                f"http_errors {errors}",
                f"in_flight_requests {snap['in_flight']}",
                f"index_words {svc.meta['distinct_words']}",
                f"index_plays {len(svc.meta['plays'])}",
                f"uptime_seconds {snap['uptime_s']}",
            ]
            for ep, samples in snap["lat_samples"].items():
                p50 = percentile(samples, 50)
                p99 = percentile(samples, 99)
                lines.append(f"latency_ms_p50{{endpoint=\"{ep}\"}} {p50}")
                lines.append(f"latency_ms_p99{{endpoint=\"{ep}\"}} {p99}")
            return "\n".join(lines) + "\n"

        def _metrics(self):
            snap = svc.metrics.snapshot()
            load1, mem_pct = svc.host_stats()
            out = []
            out.append("# HELP http_requests_total Total HTTP requests")
            out.append("# TYPE http_requests_total counter")
            seen = set()
            for (ep, st), v in sorted(snap["counts"].items()):
                out.append(f'http_requests_total{{endpoint="{ep}",'
                           f'status="{st}"}} {v}')
                seen.add(ep)
            for ep in ["/", "/search"]:
                if ep not in seen:
                    out.append(f'http_requests_total{{endpoint="{ep}",'
                               f'status="200"}} 0')
            out.append("# HELP http_request_duration_seconds "
                       "Request latency histogram")
            out.append("# TYPE http_request_duration_seconds histogram")
            for ep in ["/", "/search"]:
                total = sum(v for (e, s), v in snap["counts"].items()
                            if e == ep)
                buckets = snap["bucket_counts"]
                for le in BUCKETS:
                    c = buckets.get((ep, str(float(le))), 0)
                    out.append(f'http_request_duration_seconds_bucket'
                               f'{{endpoint="{ep}",le="{le}"}} {c}')
                out.append(f'http_request_duration_seconds_bucket'
                           f'{{endpoint="{ep}",le="+Inf"}} {total}')
                out.append(f'http_request_duration_seconds_sum'
                           f'{{endpoint="{ep}"}} '
                           f'{snap["lat_sum"].get(ep, 0.0):.6f}')
                out.append(f'http_request_duration_seconds_count'
                           f'{{endpoint="{ep}"}} {total}')
            out.append("# HELP in_flight_requests Requests in flight now")
            out.append("# TYPE in_flight_requests gauge")
            out.append(f"in_flight_requests {snap['in_flight']}")
            out.append("# HELP process_cpu_seconds_total CPU time used")
            out.append("# TYPE process_cpu_seconds_total counter")
            out.append(f"process_cpu_seconds_total {svc.cpu_seconds():.3f}")
            out.append("# HELP host_cpu_load1 1-minute system load average")
            out.append("# TYPE host_cpu_load1 gauge")
            out.append(f"host_cpu_load1 {load1}")
            out.append("# HELP host_memory_used_percent System memory used")
            out.append("# TYPE host_memory_used_percent gauge")
            out.append(f"host_memory_used_percent {mem_pct}")
            out.append("# HELP shakespeare_build_info Build version")
            out.append("# TYPE shakespeare_build_info gauge")
            out.append(f'shakespeare_build_info{{version="{svc.version}"}} 1')
            out.append("# HELP shakespeare_index_words Words in the index")
            out.append("# TYPE shakespeare_index_words gauge")
            out.append(f"shakespeare_index_words "
                       f"{svc.meta['distinct_words']}")
            return "\n".join(out) + "\n"

        def _debug_state(self):
            snap = svc.metrics.snapshot()
            hist = {}
            for ep, samples in snap["lat_samples"].items():
                hist[ep] = {
                    "count": len(samples),
                    "p50_ms": percentile(samples, 50),
                    "p95_ms": percentile(samples, 95),
                    "p99_ms": percentile(samples, 99),
                    "errors": sum(v for (e, s), v in snap["counts"].items()
                                  if e == ep and s.startswith("5")),
                }
            return json.dumps({
                "replica": svc.port, "version": svc.version,
                "uptime_s": snap["uptime_s"],
                "in_flight": snap["in_flight"],
                "counts": {f"{e}:{s}": v
                           for (e, s), v in snap["counts"].items()},
                "histograms": hist,
                "recent_requests": snap["recent"],
                "index": svc.meta,
            }, indent=2)

    return Handler


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--index", required=True)
    ap.add_argument("--state", required=True)
    ap.add_argument("--flags", required=True)
    ap.add_argument("--version-file", required=True)
    ap.add_argument("--log", required=True)
    args = ap.parse_args()
    svc = Frontend(args)
    server = ThreadingHTTPServer(("127.0.0.1", args.port),
                                 make_handler(svc))
    server.daemon_threads = True
    print(f"frontend :{args.port} version {svc.version} "
          f"({svc.meta['distinct_words']} words, "
          f"{len(svc.meta['plays'])} plays)", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
