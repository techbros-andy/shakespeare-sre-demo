#!/usr/bin/env python3
"""Check-then-fix (Ch 7 Prodtest analogue): check the service, fix what
is wrong. Idempotent — running it twice has the same effect as once.

Checks: all 3 replicas answer /healthz; the flags file mode is good.
Fix: a replica held down by the demo harness is restored via the
control surface (POST /demo/restore-replica) and waited on; a broken
flags mode is rewritten to good. Second run finds nothing to fix.
Run every 15 minutes — see check_fix.cron (the schedule is shown, not
installed, so it cannot interfere with later failure-injection chapters).
"""
import json
import time
import urllib.request

DEMO = "/home/hatch/workspace/dibya-debugs-kit/sre-guide/demo"


def get(url, timeout=5):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status
    except Exception:
        return 0


def post(url, timeout=5):
    req = urllib.request.Request(url, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status
    except Exception:
        return 0


def main():
    fixed = []
    for port in (8101, 8102, 8103):
        if get(f"http://127.0.0.1:{port}/healthz") != 200:
            print(f"CHECK: replica :{port} down - fixing (restore-replica)")
            post("http://127.0.0.1:8199/demo/restore-replica")
            fixed.append(port)
    for _ in range(20):
        if all(get(f"http://127.0.0.1:{p}/healthz") == 200
               for p in (8101, 8102, 8103)):
            break
        time.sleep(0.5)
    with open(f"{DEMO}/config/flags.json", encoding="utf-8") as fh:
        flags = json.load(fh)
    if flags.get("mode") != "good":
        print("CHECK: flags mode is not good - fixing (mode=good)")
        with open(f"{DEMO}/config/flags.json", "w", encoding="utf-8") as fh:
            json.dump({"mode": "good"}, fh)
        fixed.append("flags")
    if fixed:
        print(f"FIXED: {fixed}")
    else:
        print("CHECK: all replicas healthy, flags good - nothing to fix")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
