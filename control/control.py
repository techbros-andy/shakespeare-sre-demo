#!/usr/bin/env python3
"""Demo control surface ("the rig") — 127.0.0.1:8199, localhost only.

  /budget  live error-budget page (SLO 99.9%, budget 0.1% = 43.2 min/month,
           computed from REAL Prometheus data; window labelled) + a
           "book example" panel (99.99% / 0.01%)
  /week    live week-bar from the REAL toil log (logs/toil.jsonl)
  /pager   simulated pager — Alertmanager webhook posts here
  /demo/*  failure-injection controls (real actions on the real service)
  /webhook/pager | /webhook/ticket | /webhook/dashboard  Alertmanager receivers
  /api/state | /api/budget  JSON for the deploy script / narration checks

Every page that shows the rig is labelled "demo harness"; the pager is
labelled "simulated pager — demo". Stdlib only.

Usage: python3 control.py --demo-dir <demo/> --port 8199
"""
import argparse
import html
import json
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SLO_TARGET = 99.9            # demo SLO
BUDGET_PCT = 0.1             # 0.1% allowed errors
BUDGET_MIN_PER_MONTH = 43.2  # 0.1% of a 30-day month
PROM_URL = "http://127.0.0.1:9090"

DEFAULT_STATE = {
    "slow_ms": 0, "slow_pct": 0, "slow_ports": [], "fail": False,
    "hang_pct": 0, "degraded": False, "shed_pct": 100,
    "traffic_qps": 8, "retries": "OFF", "down": [],
    "backends": [8101, 8102, 8103],
}


class Control:
    def __init__(self, demo_dir):
        self.demo_dir = demo_dir
        self.state_path = os.path.join(demo_dir, "state.json")
        self.flags_path = os.path.join(demo_dir, "config", "flags.json")
        self.toil_path = os.path.join(demo_dir, "logs", "toil.jsonl")
        self.pager_path = os.path.join(demo_dir, "data", "pager.json")
        self.ticket_path = os.path.join(demo_dir, "repo", "tickets",
                                        "queue.md")
        self.requests_total = 0
        self.alerts_received = {"pager": 0, "ticket": 0, "dashboard": 0}

    # -- state ---------------------------------------------------------
    def load_state(self):
        try:
            with open(self.state_path, encoding="utf-8") as fh:
                data = json.load(fh)
            out = dict(DEFAULT_STATE)
            out.update(data)
            return out
        except Exception:
            return dict(DEFAULT_STATE)

    def save_state(self, state):
        tmp = self.state_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(state, fh, indent=2)
        os.replace(tmp, self.state_path)

    def log_toil(self, action, detail, kind="toil"):
        try:
            with open(self.toil_path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps({
                    "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                    "kind": kind, "action": action, "detail": detail,
                }) + "\n")
        except Exception:
            pass

    def set_flags(self, mode):
        tmp = self.flags_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"mode": mode}, fh)
        os.replace(tmp, self.flags_path)

    # -- prometheus ----------------------------------------------------
    def prom_query(self, query):
        url = (PROM_URL + "/api/v1/query?query=" +
               urllib.request.quote(query))
        try:
            with urllib.request.urlopen(url, timeout=5) as resp:
                data = json.load(resp)
            results = data.get("data", {}).get("result", [])
            if results:
                return float(results[0]["value"][1])
        except Exception:
            pass
        return None

    def budget(self):
        err = self.prom_query(
            'sum(rate(http_requests_total{status="500"}[1h])) or vector(0)')
        tot = self.prom_query('sum(rate(http_requests_total[1h]))')
        if err is None or tot is None or tot == 0:
            return {"status": "collecting",
                    "window": "last 1 h of demo traffic",
                    "slo": SLO_TARGET, "budget_pct": BUDGET_PCT,
                    "budget_min": BUDGET_MIN_PER_MONTH}
        ratio = err / tot
        consumed_min = ratio / (BUDGET_PCT / 100.0) * BUDGET_MIN_PER_MONTH
        remaining = max(0.0, BUDGET_MIN_PER_MONTH - consumed_min)
        return {"status": "live",
                "window": "last 1 h of demo traffic (Prometheus, 2 h retention)",
                "slo": SLO_TARGET, "budget_pct": BUDGET_PCT,
                "budget_min": BUDGET_MIN_PER_MONTH,
                "error_ratio_pct": round(ratio * 100, 4),
                "requests_per_s": round(tot, 2),
                "consumed_min": round(consumed_min, 2),
                "remaining_min": round(remaining, 2),
                "remaining_pct": round(100 * remaining / BUDGET_MIN_PER_MONTH, 1)}

    # -- pager / tickets ------------------------------------------------
    def pager_alerts(self):
        try:
            with open(self.pager_path, encoding="utf-8") as fh:
                return json.load(fh)
        except Exception:
            return []

    def record_alert(self, receiver, payload):
        self.alerts_received[receiver] = \
            self.alerts_received.get(receiver, 0) + 1
        alerts = payload.get("alerts", []) if isinstance(payload, dict) else []
        now = time.strftime("%Y-%m-%dT%H:%M:%S")
        if receiver == "pager":
            stored = self.pager_alerts()
            for a in alerts:
                stored.append({
                    "ts": now,
                    "status": a.get("status"),
                    "alert": a.get("labels", {}).get("alertname"),
                    "severity": a.get("labels", {}).get("severity"),
                    "summary": a.get("annotations", {}).get("summary", ""),
                    "description": a.get("annotations", {}).get("description", ""),
                })
            stored = stored[-50:]
            tmp = self.pager_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(stored, fh, indent=2)
            os.replace(tmp, self.pager_path)
            for a in alerts:
                self.log_toil("pager-page",
                              f"{a.get('labels', {}).get('alertname')}: "
                              f"{a.get('annotations', {}).get('summary', '')}",
                              kind="on-call")
        elif receiver == "ticket":
            os.makedirs(os.path.dirname(self.ticket_path), exist_ok=True)
            with open(self.ticket_path, "a", encoding="utf-8") as fh:
                for a in alerts:
                    labels = a.get("labels", {})
                    ann = a.get("annotations", {})
                    fh.write(f"\n## {now} — {labels.get('alertname')}\n\n"
                             f"- Severity: {labels.get('severity')}\n"
                             f"- Status: {a.get('status')}\n"
                             f"- Summary: {ann.get('summary', '')}\n"
                             f"- Detail: {ann.get('description', '')}\n")
            self.log_toil("ticket-filed",
                          f"{len(alerts)} alert(s) filed as ticket(s)",
                          kind="on-call")
        else:
            self.log_toil("alert-to-dashboard",
                          f"{len(alerts)} alert(s) routed to dashboards",
                          kind="engineering")

    # -- failure injection ----------------------------------------------
    def pid_of(self, name):
        try:
            with open(os.path.join(self.demo_dir, "data", "pids",
                                   f"{name}.pid")) as fh:
                return int(fh.read().strip())
        except Exception:
            return None

    def kill_replica(self):
        state = self.load_state()
        for port in (8101, 8102, 8103):
            if port in state["down"]:
                continue
            pid = self.pid_of(f"frontend-{port}")
            if pid:
                try:
                    os.kill(pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
            state["down"] = sorted(set(state["down"]) | {port})
            self.save_state(state)
            self.log_toil("kill-replica",
                          f"replica :{port} (pid {pid}) stopped and held "
                          f"down by demo harness")
            return f"replica :{port} stopped and held down (supervisor " \
                   f"will NOT restart it until reset / restore-replica)"
        return "all replicas already down"

    def restore_replicas(self):
        state = self.load_state()
        state["down"] = []
        self.save_state(state)
        self.log_toil("restore-replica",
                      "down-list cleared; supervisor restarting replicas",
                      kind="engineering")
        return "down-list cleared — supervisor is restarting the replicas"

    def add_replica(self):
        """Start a 4th frontend replica (:8104) and add it to the proxy's
        backend list (Ch 4 SLO control loop: add a server, watch latency
        fall). The supervisor does NOT watch :8104; remove-replica stops
        it again. Same command line the supervisor uses for :8101-8103."""
        state = self.load_state()
        backends = list(state.get("backends") or [8101, 8102, 8103])
        if 8104 in backends:
            return "replica :8104 already in the backend list"
        pid = self.pid_of("frontend-8104")
        if pid:
            try:
                os.kill(pid, 0)
                return "replica :8104 already running"
            except ProcessLookupError:
                pass
        cmd = [sys.executable,
               os.path.join(self.demo_dir, "shakespeare", "frontend.py"),
               "--port", "8104",
               "--index", os.path.join(self.demo_dir, "data", "index.json"),
               "--state", self.state_path,
               "--flags", self.flags_path,
               "--version-file", os.path.join(self.demo_dir, "VERSION"),
               "--log", os.path.join(self.demo_dir, "logs",
                                     "frontend-8104.log")]
        proc = subprocess.Popen(
            cmd, stdout=open(os.path.join(self.demo_dir, "logs",
                                          "frontend-8104.out"), "a",
                             encoding="utf-8"),
            stderr=subprocess.STDOUT)
        with open(os.path.join(self.demo_dir, "data", "pids",
                               "frontend-8104.pid"), "w") as fh:
            fh.write(str(proc.pid))
        state["backends"] = sorted(set(backends) | {8104})
        self.save_state(state)
        self.log_toil("add-replica",
                      "replica :8104 started (pid %d) and added to the "
                      "proxy backend list" % proc.pid, kind="engineering")
        return (f"replica :8104 started (pid {proc.pid}); proxy now "
                f"round-robins over {state['backends']}")

    def remove_replica(self):
        """Stop :8104 and restore the 3-replica backend list."""
        state = self.load_state()
        pid = self.pid_of("frontend-8104")
        if pid:
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        state["backends"] = [8101, 8102, 8103]
        self.save_state(state)
        self.log_toil("remove-replica",
                      "replica :8104 stopped; proxy back to 3 replicas",
                      kind="engineering")
        return "replica :8104 stopped; proxy back to :8101 :8102 :8103"

    def kill_port(self, port):
        """Stop one replica by port and hold it down (Ch 2 / Ch 5: hold
        :8102 down so a hand restart can be shown without the supervisor
        racing it)."""
        state = self.load_state()
        if port in state["down"]:
            return f"replica :{port} already down"
        pid = self.pid_of(f"frontend-{port}")
        if pid:
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        state["down"] = sorted(set(state["down"]) | {port})
        self.save_state(state)
        self.log_toil("kill-replica",
                      f"replica :{port} (pid {pid}) stopped and held down "
                      f"by demo harness")
        return (f"replica :{port} stopped and held down (supervisor will "
                f"NOT restart it until reset / restore-replica)")

    def do_action(self, action):
        state = self.load_state()
        if action == "surge":
            state["traffic_qps"] = 40
            msg = "traffic generator raised to 40 QPS"
            self.log_toil("surge", msg)
        elif action == "slow":
            state["slow_ports"] = [8102]
            state["slow_ms"] = 800
            msg = "replica :8102 slowed by +800 ms per request"
            self.log_toil("slow", msg)
        elif action == "fail":
            state["fail"] = True
            msg = "search lookups now fail (HTTP 500)"
            self.log_toil("fail", msg)
        elif action == "add-replica":
            return self.add_replica()
        elif action == "remove-replica":
            return self.remove_replica()
        elif action == "slow-5pct":
            state["slow_pct"] = 5
            state["slow_ms"] = 800
            state["slow_ports"] = []
            msg = ("5% of search requests now slow (+800 ms) — the tail "
                   "demo (Ch 4)")
            self.log_toil("slow-5pct", msg)
        elif action == "slow-off":
            state["slow_pct"] = 0
            state["slow_ms"] = 0
            state["slow_ports"] = []
            msg = "slow-request injection cleared"
            self.log_toil("slow-off", msg, kind="engineering")
        elif action == "kill-replica":
            return self.kill_replica()
        elif action.startswith("kill-") and action[5:].isdigit():
            return self.kill_port(int(action[5:]))
        elif action == "restore-replica":
            return self.restore_replicas()
        elif action == "bad-config":
            self.set_flags("broken")
            msg = ("breaking config pushed (flags mode=broken) — the next "
                   "search request crashes the replica; the supervisor "
                   "restarts it, and it crashes again (crash loop)")
            self.log_toil("bad-config", msg)
        elif action == "rollback":
            self.set_flags("good")
            for k in ("fail", "degraded"):
                state[k] = False
            state["slow_ms"] = 0
            state["slow_pct"] = 0
            state["slow_ports"] = []
            state["hang_pct"] = 0
            state["shed_pct"] = 100
            msg = "last good config restored (flags mode=good, injections cleared)"
            self.log_toil("rollback", msg, kind="engineering")
        elif action == "hang-5pct":
            state["hang_pct"] = 5
            msg = "5% of search requests now hang (never complete)"
            self.log_toil("hang-5pct", msg)
        elif action == "retries-on":
            state["retries"] = "ON"
            msg = "traffic generator retries ON (per-request budget 3, per-client 10%)"
            self.log_toil("retries-on", msg, kind="engineering")
        elif action == "retries-off":
            state["retries"] = "OFF"
            msg = "traffic generator retries OFF"
            self.log_toil("retries-off", msg, kind="engineering")
        elif action == "shed-1pct":
            state["shed_pct"] = 1
            msg = "load balancer shedding to 1% of traffic (recovery)"
            self.log_toil("shed-1pct", msg, kind="engineering")
        elif action == "reset":
            self.set_flags("good")
            state = dict(DEFAULT_STATE)
            msg = ("everything reset: injections cleared, replicas restored, "
                   "traffic back to 8 QPS, retries OFF")
            self.log_toil("reset", msg, kind="engineering")
        else:
            return f"unknown action: {action}"
        self.save_state(state)
        return msg


PAGE_CSS = ("body{background:#0D1117;color:#E6EDF3;font-family:system-ui,"
            "sans-serif;max-width:900px;margin:40px auto;padding:0 20px}"
            "a{color:#C8F560} h1,h2{color:#C8F560}"
            ".tag{display:inline-block;border:1px solid #C8F560;color:#C8F560;"
            "padding:2px 8px;border-radius:12px;font-size:13px}"
            ".bar{height:34px;border:1px solid #30363D;border-radius:6px;"
            "overflow:hidden;display:flex}"
            ".green{background:#C8F560} .red{background:#FF7B72}"
            "table{border-collapse:collapse} td,th{border:1px solid #30363D;"
            "padding:6px 10px;text-align:left}"
            "button{background:#C8F560;color:#0D1117;border:0;padding:10px 16px;"
            "font-size:16px;cursor:pointer;margin:4px}"
            ".pager{background:#000;color:#FF7B72;font-size:28px;padding:30px;"
            "border:2px solid #FF7B72;border-radius:8px}"
            ".muted{color:#8B949E}")


def page(title, body, extra_tag=""):
    return ("<!DOCTYPE html><html><head><meta charset='utf-8'>"
            f"<title>{html.escape(title)}</title>"
            f"<style>{PAGE_CSS}</style></head><body>"
            f"<p><span class='tag'>demo harness</span> {extra_tag}</p>"
            f"{body}</body></html>")


def make_handler(ctrl):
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

        def _read_json(self):
            try:
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n) if n else b"{}"
                return json.loads(raw.decode("utf-8") or "{}")
            except Exception:
                return {}

        def do_GET(self):
            ctrl.requests_total += 1
            path = self.path.split("?", 1)[0]
            if path == "/":
                body = ("<h1>Shakespeare SRE demo — control surface</h1>"
                        "<p>The rig for the Dibya Debugs SRE guide. "
                        "Localhost only.</p><ul>"
                        "<li><a href='/budget'>/budget</a> — live error-budget page</li>"
                        "<li><a href='/week'>/week</a> — live week-bar (toil log)</li>"
                        "<li><a href='/pager'>/pager</a> — simulated pager</li>"
                        "<li><a href='/demo'>/demo</a> — failure-injection controls</li>"
                        "</ul>")
                self._send(200, page("Demo control", body))
            elif path == "/budget":
                self._send(200, page("Error budget", self._budget_page()))
            elif path == "/week":
                self._send(200, page("Week bar", self._week_page()))
            elif path == "/pager":
                self._send(200, page("Simulated pager", self._pager_page(),
                                     "<span class='tag'>simulated pager — demo</span>"))
            elif path == "/demo":
                self._send(200, page("Demo controls", self._demo_page()))
            elif path == "/api/state":
                self._send(200, json.dumps(ctrl.load_state(), indent=2),
                           "application/json")
            elif path == "/api/budget":
                self._send(200, json.dumps(ctrl.budget(), indent=2),
                           "application/json")
            elif path == "/metrics":
                self._send(200, self._metrics(), "text/plain")
            elif path == "/healthz":
                self._send(200, "ok\n", "text/plain")
            else:
                self._send(404, page("404", "<h1>404</h1>"), )
            return

        def do_POST(self):
            ctrl.requests_total += 1
            path = self.path.split("?", 1)[0]
            if path.startswith("/webhook/"):
                receiver = path.split("/")[2]
                if receiver in ("pager", "ticket", "dashboard"):
                    ctrl.record_alert(receiver, self._read_json())
                    self._send(200, "ok\n", "text/plain")
                else:
                    self._send(404, "unknown receiver\n", "text/plain")
                return
            if path.startswith("/demo/"):
                action = path.split("/")[2]
                msg = ctrl.do_action(action)
                body = (f"<h1>Demo action: {html.escape(action)}</h1>"
                        f"<p>{html.escape(msg)}</p>"
                        f"<p><a href='/demo'>Back to controls</a></p>")
                self._send(200, page("Demo action", body))
                return
            if path == "/pager/ack":
                self._read_json()
                alerts = ctrl.pager_alerts()
                if alerts:
                    alerts[-1]["acked"] = True
                    tmp = ctrl.pager_path + ".tmp"
                    with open(tmp, "w", encoding="utf-8") as fh:
                        json.dump(alerts, fh, indent=2)
                    os.replace(tmp, ctrl.pager_path)
                ctrl.log_toil("pager-ack", "latest page acknowledged",
                              kind="on-call")
                self._send(200, page("Pager",
                                     "<h1>Acknowledged</h1>"
                                     "<p><a href='/pager'>Back to pager</a></p>"))
                return
            self._send(404, "not found\n", "text/plain")

        # -- pages ------------------------------------------------------
        def _budget_page(self):
            b = ctrl.budget()
            if b["status"] == "collecting":
                bar = ("<p>Collecting data — no requests in the window yet. "
                       "Start the traffic generator and wait a minute.</p>")
                nums = ""
            else:
                rem = b["remaining_pct"]
                bar = (f"<div class='bar'><div class='green' "
                       f"style='width:{rem}%'></div><div class='red' "
                       f"style='width:{100 - rem}%'></div></div>"
                       f"<p>Budget remaining: <b>{b['remaining_min']} min/month"
                       f"</b> ({rem}% of {b['budget_min']} min) — "
                       f"consumed {b['consumed_min']} min. "
                       f"Error ratio {b['error_ratio_pct']}% over the window; "
                       f"traffic {b['requests_per_s']} req/s.</p>")
                nums = ""
            return (f"<h1>Error budget — Shakespeare search</h1>"
                    f"<p>SLO <b>{b['slo']}%</b> availability — budget "
                    f"<b>{b['budget_pct']}% = {b['budget_min']} min/month</b>. "
                    f"Window: <b>{html.escape(b['window'])}</b> "
                    f"(computed from real Prometheus data).</p>"
                    f"{bar}{nums}"
                    f"<h2>Book example</h2>"
                    f"<p>99.99% target, 0.01% budget — the bar from the book: "
                    f"52.6 minutes of downtime allowed per year. Our demo "
                    f"runs at 99.9% / 0.1% (43.2 min/month) above.</p>"
                    f"<div class='bar'><div class='green' style='width:99.99%'>"
                    f"</div><div class='red' style='width:0.01%'></div></div>"
                    f"<p class='muted'>Green = the promise. Red = the budget. "
                    f"When the red slice is gone, releases freeze.</p>")

        def _week_page(self):
            entries = []
            try:
                with open(ctrl.toil_path, encoding="utf-8") as fh:
                    for line in fh:
                        try:
                            entries.append(json.loads(line))
                        except Exception:
                            pass
            except OSError:
                pass
            now = time.time()
            week_ago = now - 7 * 86400
            counts = {"toil": 0, "engineering": 0, "on-call": 0}
            for e in entries:
                ts = time.mktime(time.strptime(e.get("ts", "1970-01-01 00:00:00"),
                                               "%Y-%m-%dT%H:%M:%S"))
                if ts >= week_ago and e.get("kind") in counts:
                    counts[e["kind"]] += 1
            total = sum(counts.values()) or 1
            rows = ""
            for kind, label, color in (
                    ("engineering", "Engineering (building, automating)",
                     "#C8F560"),
                    ("toil", "Toil (manual, repetitive, automatable)",
                     "#FF7B72"),
                    ("on-call", "On-call (pages, incidents)", "#58A6FF")):
                pct = 100.0 * counts[kind] / total
                rows += (f"<tr><td>{label}</td><td>{counts[kind]} logged "
                         f"actions</td><td>{pct:.0f}%</td></tr>")
            bar = ("<div class='bar'>" +
                   "".join(
                       f"<div style='width:{100.0 * counts[k]:.1f}%;"
                       f"background:{c}'></div>"
                       for k, c in (("engineering", "#C8F560"),
                                    ("toil", "#FF7B72"),
                                    ("on-call", "#58A6FF"))) + "</div>")
            return (f"<h1>The engineer's week — live from the toil log</h1>"
                    f"<p>Every manual action (restarts, deploys, config "
                    f"edits, pages) is logged with a timestamp in "
                    f"<span class='muted'>logs/toil.jsonl</span>. This bar "
                    f"is rendered from that real log — last 7 days, "
                    f"{len(entries)} entries total.</p>{bar}"
                    f"<p>The book's rule: toil must stay under <b>50%</b> of "
                    f"an SRE's time — the cap is the line the green slice "
                    f"must not cross.</p><table><tr><th>Kind</th><th>Actions</th>"
                    f"<th>Share</th></tr>{rows}</table>")

        def _pager_page(self):
            alerts = ctrl.pager_alerts()
            if not alerts:
                return ("<h1>Pager — quiet</h1>"
                        "<p class='muted'>Simulated pager — demo. No pages "
                        "received yet. When Alertmanager fires, the alert "
                        "appears here full-screen.</p>")
            a = alerts[-1]
            ack = " (acknowledged)" if a.get("acked") else ""
            return (f"<h1>Pager — PAGE{html.escape(ack)}</h1>"
                    f"<div class='pager'>"
                    f"{html.escape(a.get('alert', 'ALERT'))}<br>"
                    f"{html.escape(a.get('summary', ''))}<br>"
                    f"<span style='font-size:18px;color:#E6EDF3'>"
                    f"{html.escape(a.get('ts', ''))} — severity "
                    f"{html.escape(a.get('severity', ''))}</span></div>"
                    f"<p>{html.escape(a.get('description', ''))}</p>"
                    f"<form action='/pager/ack' method='post'>"
                    f"<button type='submit'>Acknowledge page</button></form>"
                    f"<p class='muted'>Simulated pager — demo. "
                    f"{len(alerts)} page(s) received in total.</p>")

        def _demo_page(self):
            state = ctrl.load_state()
            actions = [
                ("surge", "Surge — raise traffic to 40 QPS"),
                ("slow", "Slow — +800 ms on replica :8102"),
                ("fail", "Fail — search lookups return 500"),
                ("kill-replica", "Kill replica — stop one replica (held down)"),
                ("kill-8102", "Kill :8102 — hold that replica down"),
                ("restore-replica", "Restore replica — let the supervisor restart it"),
                ("bad-config", "Bad config — push a breaking config (crash loop)"),
                ("rollback", "Rollback — restore last good config"),
                ("hang-5pct", "Hang 5% — 5% of requests never complete"),
                ("slow-5pct", "Slow 5% — 5% of requests +800 ms (tail demo)"),
                ("slow-off", "Slow off — clear slow-request injection"),
                ("add-replica", "Add replica — start :8104 (control loop)"),
                ("remove-replica", "Remove replica — stop :8104"),
                ("retries-on", "Retries ON (Ch 14 experiment)"),
                ("retries-off", "Retries OFF (Ch 14 experiment)"),
                ("shed-1pct", "Shed to 1% — recovery (Ch 14)"),
                ("reset", "Reset — restore everything"),
            ]
            forms = "".join(
                f"<form action='/demo/{a}' method='post' "
                f"style='display:inline'>"
                f"<button type='submit'>{label}</button></form>"
                for a, label in actions)
            rows = "".join(
                f"<tr><td>{html.escape(str(k))}</td>"
                f"<td>{html.escape(str(v))}</td></tr>"
                for k, v in sorted(state.items()))
            return (f"<h1>Demo controls — failure injection</h1>"
                    f"<p>Every button is a <b>real action</b> on the real "
                    f"service. Watch the Grafana dashboard react in the "
                    f"same take.</p>{forms}"
                    f"<h2>Current state</h2><table>{rows}</table>"
                    f"<p class='muted'>State file: state.json — also readable "
                    f"at /api/state.</p>")

        def _metrics(self):
            out = ["# HELP control_requests_total Control surface requests",
                   "# TYPE control_requests_total counter",
                   f"control_requests_total {ctrl.requests_total}",
                   "# HELP control_alerts_received_total Alerts by receiver",
                   "# TYPE control_alerts_received_total counter"]
            for recv, v in ctrl.alerts_received.items():
                out.append(f'control_alerts_received_total{{receiver="{recv}"}} {v}')
            return "\n".join(out) + "\n"

    return Handler


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo-dir", required=True)
    ap.add_argument("--port", type=int, default=8199)
    args = ap.parse_args()
    ctrl = Control(args.demo_dir)
    server = ThreadingHTTPServer(("127.0.0.1", args.port),
                                 make_handler(ctrl))
    server.daemon_threads = True
    print(f"control surface :{args.port} (demo harness, localhost only)",
          flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
