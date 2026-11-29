#!/usr/bin/env python3
"""Traffic generator — the "people" in the Ch 1 picture.

Steady search traffic against the load balancer (baseline ~8 QPS,
adjustable live via state.json traffic_qps), with a switchable retry
policy (state.json retries: OFF / ON; per-request budget 3 attempts,
per-client budget 10% — the book's Ch 14 numbers, as real config).

Writes live counters to data/traffic.json every second so the control
surface and the narration can read real numbers off it.

Stdlib only. Usage: python3 traffic.py --state state.json \
  --proxy http://127.0.0.1:8100 --index data/index.json \
  --log logs/traffic.log --status data/traffic.json
"""
import argparse
import json
import os
import random
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from concurrent.futures import ThreadPoolExecutor

DEFAULT_WORDS = ["the", "to", "and", "love", "king", "death", "life",
                 "heart", "night", "day", "man", "lord", "good", "thy",
                 "thou", "be", "hamlet", "macbeth", "romeo", "dream",
                 "fair", "sweet", "time", "world", "soul", "eye"]


def load_state(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return {}


class Traffic:
    def __init__(self, args):
        self.args = args
        self.lock = threading.Lock()
        self.total = 0
        self.errors = 0
        self.retries_used = 0
        self.lat = deque(maxlen=500)
        self.window = deque()  # (ts, was_retry) for the 60 s budget window
        self.words = list(DEFAULT_WORDS)
        self._load_words()
        self.running = True

    def _load_words(self):
        try:
            with open(self.args.index, encoding="utf-8") as fh:
                data = json.load(fh)
            words = data["words"]
            common = [w for w, occ in words.items() if len(occ) >= 3]
            random.shuffle(common)
            picked = [w for w in DEFAULT_WORDS if w in words]
            self.words = picked + common[:60]
        except Exception:
            pass

    def _budget_ok(self):
        """Per-client retry budget: retries <= 10% of requests in 60 s."""
        now = time.time()
        with self.lock:
            while self.window and self.window[0][0] < now - 60:
                self.window.popleft()
            n = len(self.window)
            r = sum(1 for _, was_retry in self.window if was_retry)
        if n < 20:
            return True
        return (r + 1) / (n + 1) <= 0.10

    def _one_request(self, word):
        url = f"{self.args.proxy}/search?q={word}"
        try:
            with urllib.request.urlopen(url, timeout=2) as resp:
                resp.read()
                return resp.status, None
        except urllib.error.HTTPError as exc:
            return exc.code, None
        except Exception as exc:
            return 0, str(exc)

    def task(self):
        word = random.choice(self.words)
        state = load_state(self.args.state)
        retries_on = str(state.get("retries", "OFF")).upper() == "ON"
        attempts = 0
        status = 0
        t0 = time.time()
        while True:
            attempts += 1
            status, _ = self._one_request(word)
            if status == 200 or not retries_on or attempts >= 3:
                break
            if not self._budget_ok():
                break
            with self.lock:
                self.retries_used += 1
                self.window.append((time.time(), True))
            time.sleep(0.05 * (2 ** (attempts - 1)) * random.uniform(0.5, 1.5))
        latency = time.time() - t0
        with self.lock:
            self.total += 1
            self.window.append((time.time(), False))
            if status != 200:
                self.errors += 1
            self.lat.append(latency)

    def status_loop(self):
        last_total, last_ts = 0, time.time()
        while self.running:
            time.sleep(1)
            with self.lock:
                total, errors, retries = (self.total, self.errors,
                                         self.retries_used)
                samples = sorted(self.lat)
            now = time.time()
            qps = (total - last_total) / max(0.001, now - last_ts)
            last_total, last_ts = total, now
            avg_ms = (round(sum(samples) / len(samples) * 1000, 1)
                      if samples else 0.0)
            p95_ms = (round(samples[min(len(samples) - 1,
                                        int(0.95 * len(samples)))] * 1000, 1)
                      if samples else 0.0)
            state = load_state(self.args.state)
            payload = {
                "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "qps_target": state.get("traffic_qps", 8),
                "qps_measured": round(qps, 2),
                "total_requests": total,
                "errors": errors,
                "retries_used": retries,
                "retry_policy": state.get("retries", "OFF"),
                "avg_latency_ms": avg_ms,
                "p95_latency_ms": p95_ms,
            }
            tmp = self.args.status + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(payload, fh)
            os.replace(tmp, self.args.status)

    def run(self):
        threading.Thread(target=self.status_loop, daemon=True).start()
        with ThreadPoolExecutor(max_workers=16) as pool:
            while self.running:
                state = load_state(self.args.state)
                qps = float(state.get("traffic_qps", 8) or 8)
                pool.submit(self.task)
                time.sleep(1.0 / max(1.0, qps))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", required=True)
    ap.add_argument("--proxy", default="http://127.0.0.1:8100")
    ap.add_argument("--index", required=True)
    ap.add_argument("--log", required=True)
    ap.add_argument("--status", required=True)
    args = ap.parse_args()
    print(f"traffic generator -> {args.proxy} "
          f"(baseline ~8 QPS, retries OFF)", flush=True)
    Traffic(args).run()


if __name__ == "__main__":
    main()
