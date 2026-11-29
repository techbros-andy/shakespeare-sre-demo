#!/usr/bin/env python3
"""Supervisor watchdog — the demo's "system that heals itself" (Ch 7, stage 5).

Watches the 3 frontend replicas + the proxy. If one exits and it is not
in the state's `down` list, restarts it after a short delay and logs the
restart with a timestamp — to logs/supervisor.log and to the toil log
(logs/toil.jsonl, kind=engineering).

The `down` list is how the control surface holds a replica down for a
cascade demo (kill-replica); /demo/reset clears it and the replica
comes back.

Stdlib only. Usage:
  python3 supervisor.py --demo-dir <demo/> --log logs/supervisor.log
"""
import argparse
import json
import os
import signal
import subprocess
import sys
import time

REPLICA_PORTS = [8101, 8102, 8103]
PROXY_PORT = 8100


def load_state(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return {}


def log_toil(demo_dir, action, detail, kind="engineering"):
    path = os.path.join(demo_dir, "logs", "toil.jsonl")
    try:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({
                "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "kind": kind, "action": action, "detail": detail,
            }) + "\n")
    except Exception:
        pass


class Supervisor:
    def __init__(self, demo_dir, log_path):
        self.demo_dir = demo_dir
        self.log_fh = open(log_path, "a", encoding="utf-8", buffering=1)
        self.pid_dir = os.path.join(demo_dir, "data", "pids")
        os.makedirs(self.pid_dir, exist_ok=True)
        self.procs = {}   # name -> Popen
        self.next_try = {}  # name -> earliest restart time
        self.down_logged = set()
        self.running = True

    def log(self, msg):
        line = f"{time.strftime('%Y-%m-%dT%H:%M:%S')} supervisor: {msg}"
        print(line, flush=True)
        try:
            self.log_fh.write(line + "\n")
        except Exception:
            pass

    def _cmd(self, name):
        py = sys.executable
        d = self.demo_dir
        if name == "proxy":
            return [py, os.path.join(d, "shakespeare", "proxy.py"),
                    "--port", "8100", "--state", os.path.join(d, "state.json"),
                    "--log", os.path.join(d, "logs", "proxy.log")]
        port = int(name.split("-")[1])
        return [py, os.path.join(d, "shakespeare", "frontend.py"),
                "--port", str(port),
                "--index", os.path.join(d, "data", "index.json"),
                "--state", os.path.join(d, "state.json"),
                "--flags", os.path.join(d, "config", "flags.json"),
                "--version-file", os.path.join(d, "VERSION"),
                "--log", os.path.join(d, "logs", f"frontend-{port}.log")]

    def _pidfile(self, name):
        return os.path.join(self.pid_dir, f"{name}.pid")

    def start(self, name):
        proc = subprocess.Popen(self._cmd(name),
                                stdout=open(os.path.join(
                                    self.demo_dir, "logs", f"{name}.out"),
                                    "a", encoding="utf-8"),
                                stderr=subprocess.STDOUT)
        self.procs[name] = proc
        with open(self._pidfile(name), "w") as fh:
            fh.write(str(proc.pid))
        self.log(f"started {name} (pid {proc.pid})")

    def stop_all(self):
        for name, proc in list(self.procs.items()):
            try:
                proc.terminate()
            except Exception:
                pass
        deadline = time.time() + 5
        for name, proc in list(self.procs.items()):
            try:
                proc.wait(timeout=max(0, deadline - time.time()))
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        for name in list(self.procs):
            try:
                os.remove(self._pidfile(name))
            except OSError:
                pass

    def run(self):
        names = ["proxy"] + [f"frontend-{p}" for p in REPLICA_PORTS]
        for n in names:
            self.start(n)
            self.next_try[n] = 0
        while self.running:
            state = load_state(os.path.join(self.demo_dir, "state.json"))
            down = set(state.get("down", []))
            for name in names:
                proc = self.procs.get(name)
                if proc is None or proc.poll() is not None:
                    if name.startswith("frontend-"):
                        port = int(name.split("-")[1])
                        if port in down:
                            if name not in self.down_logged:
                                self.log(f"{name} is held down by demo "
                                         f"harness (not restarting)")
                                self.down_logged.add(name)
                            self.procs[name] = None
                            continue
                        self.down_logged.discard(name)
                    if time.time() < self.next_try.get(name, 0):
                        continue
                    code = proc.returncode if proc is not None else "?"
                    self.log(f"{name} exited (code {code}) — restarting "
                             f"in 2 s")
                    log_toil(self.demo_dir, "supervisor-restart",
                             f"{name} exited code {code}; restarted")
                    self.next_try[name] = time.time() + 2
                    self.start(name)
            time.sleep(1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo-dir", required=True)
    ap.add_argument("--log", required=True)
    args = ap.parse_args()
    sup = Supervisor(args.demo_dir, args.log)

    def _stop(signum, frame):
        sup.running = False
        sup.stop_all()
        sys.exit(0)

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    sup.run()


if __name__ == "__main__":
    main()
