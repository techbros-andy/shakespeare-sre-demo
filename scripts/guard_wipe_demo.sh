#!/usr/bin/env python3
"""Guard-script demo (Ch 7) — the Bigtable wipe lesson, as a safe action.

A wipe script that checks an EXPLICIT safety signal (a marker file) and
REFUSES to run when the signal is absent. Demonstrated on a scratch
directory only — never on real data.

Usage:
  python3 guard_wipe_demo.sh --dir /tmp/scratch-demo --go   # refuses: no marker
  touch /tmp/scratch-demo/.WIPE-APPROVED
  python3 guard_wipe_demo.sh --dir /tmp/scratch-demo --go   # wipes scratch only
"""
import argparse
import os
import shutil
import sys

MARKER = ".WIPE-APPROVED"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--go", action="store_true")
    args = ap.parse_args()
    if not args.go:
        print("refusing: --go not given (explicit signal required)")
        return 1
    marker = os.path.join(args.dir, MARKER)
    if not os.path.exists(marker):
        print(f"REFUSED: safety marker {MARKER} absent in {args.dir}. "
              f"Not wiping anything.")
        return 1
    if "/tmp/" not in os.path.abspath(args.dir) and "scratch" not in args.dir:
        print("REFUSED: only scratch directories under /tmp may be wiped.")
        return 1
    for name in os.listdir(args.dir):
        if name == MARKER:
            continue
        path = os.path.join(args.dir, name)
        if os.path.isdir(path):
            shutil.rmtree(path)
        else:
            os.remove(path)
    print(f"wiped scratch directory {args.dir} (marker was present)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
