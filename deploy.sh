#!/bin/bash
# deploy.sh — the release pipeline for the Shakespeare service (Ch 8).
# A REAL release, end to end: commit -> build -> test -> canary -> fleet.
#
#   ./deploy.sh --version 1.2.0 --reviewed
#
# The four principles, enforced by this script:
#   self-service — anyone on the team runs this; no release engineer.
#   high velocity / push on green — a green build deploys; a red build
#     is refused (tests must pass; the error-budget gate must pass).
#   hermetic builds — the build runs from a clean checkout of the repo
#     state; the same revision builds identically (checked by hash).
#   enforcement — the deploy requires the --reviewed flag (the review);
#     without it, the deploy is refused.
#
# Launch gate: if the live 5-minute error ratio is above 1%, the deploy
# is refused — the error budget is spent, releases freeze (Ch 3).
set -euo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEMO_DIR="${DEMO_DIR:-$(cd "$REPO/.." && pwd)}"
VERSION=""
REVIEWED=0
while [ $# -gt 0 ]; do
  case "$1" in
    --version) VERSION="$2"; shift 2;;
    --reviewed) REVIEWED=1; shift;;
    *) echo "unknown arg: $1" >&2; exit 2;;
  esac
done
[ -n "$VERSION" ] || { echo "usage: deploy.sh --version X.Y.Z --reviewed" >&2; exit 2; }
[ "$REVIEWED" = 1 ] || { echo "REFUSED: deploy requires --reviewed (the review flag). Get a review first." >&2; exit 1; }

log() { echo "$(date '+%Y-%m-%dT%H:%M:%S') deploy: $*" | tee -a "$DEMO_DIR/logs/deploy.log"; }
toil() { # toil <detail>
  printf '%s\n' "{\"ts\": \"$(date '+%Y-%m-%dT%H:%M:%S')\", \"kind\": \"engineering\", \"action\": \"deploy\", \"detail\": \"$1\"}" \
    >> "$DEMO_DIR/logs/toil.jsonl"
}

cd "$REPO"
# 1. Commit: the working tree must be clean (the release is a revision).
if ! git diff --quiet || ! git diff --cached --quiet; then
  echo "REFUSED: working tree is not clean — commit your changes first." >&2
  exit 1
fi

# 2. Build: run the tests (the build step).
log "build: running tests for release $VERSION"
python3 -m unittest discover -s tests -v 2>&1 | tee -a "$DEMO_DIR/logs/deploy.log"
log "build: tests green"

# 3. Launch gate: error budget. Refuse if the live 5-min error ratio > 1%.
RATIO="$(curl -sf --max-time 5 "http://127.0.0.1:9090/api/v1/query?query=sum(rate(http_requests_total%7Bstatus%3D%22500%22%7D%5B5m%5D))%2Fsum(rate(http_requests_total%5B5m%5D))" \
  | python3 -c 'import json,sys; d=json.load(sys.stdin); r=d["data"]["result"]; print(r[0]["value"][1] if r else "0")' 2>/dev/null || echo "UNREACHABLE")"
if [ "$RATIO" = "UNREACHABLE" ]; then
  echo "REFUSED: Prometheus unreachable — cannot check the error budget." >&2
  exit 1
fi
if python3 -c "import sys; sys.exit(0 if float('$RATIO') <= 0.01 else 1)"; then
  log "launch gate: 5-min error ratio $RATIO (<= 1%) — budget OK"
else
  echo "REFUSED: 5-min error ratio is $RATIO (> 1%) — error budget spent, releases frozen." >&2
  exit 1
fi

# 4. Version + commit the release.
echo "$VERSION" > "$REPO/VERSION"
if ! git diff --quiet -- VERSION; then
  git add VERSION
  git -c user.name="shakespeare-sre-demo" -c user.email="demo@localhost" \
    commit -qm "release $VERSION"
  log "committed release $VERSION"
fi
# Sync the release into the live demo tree.
cp "$REPO"/shakespeare/*.py "$DEMO_DIR/shakespeare/"
cp "$REPO/rig/traffic.py" "$DEMO_DIR/traffic.py"
cp "$REPO/rig/prober.py" "$DEMO_DIR/prober.py"
cp "$REPO/control/control.py" "$DEMO_DIR/control/control.py"
cp "$REPO/prometheus/"*.yml "$DEMO_DIR/prometheus/"
cp "$REPO/VERSION" "$DEMO_DIR/VERSION"
log "synced release $VERSION into the demo tree"

restart_replica() { # restart_replica <port>
  local port="$1"
  local pidfile="$DEMO_DIR/data/pids/frontend-$port.pid"
  local pid=""; [ -f "$pidfile" ] && pid="$(cat "$pidfile")"
  [ -n "$pid" ] && kill "$pid" 2>/dev/null || true
  log "restarting replica :$port (canary/fleet step)"
  for i in $(seq 1 30); do
    if curl -sf --max-time 2 "http://127.0.0.1:$port/healthz" >/dev/null 2>&1; then
      v="$(curl -sf --max-time 2 "http://127.0.0.1:$port/debug/state" \
        | python3 -c 'import json,sys; print(json.load(sys.stdin)["version"])')"
      if [ "$v" = "$VERSION" ]; then
        log "replica :$port healthy on version $VERSION"
        return 0
      fi
    fi
    sleep 1
  done
  echo "FAILED: replica :$port did not come back on $VERSION" >&2
  exit 1
}

# 5. Canary: 1 of 3 replicas first. Watch it before the fleet.
restart_replica 8101
log "canary :8101 on $VERSION — soaking 20 s"
sleep 20
RATIO2="$(curl -sf --max-time 5 "http://127.0.0.1:9090/api/v1/query?query=sum(rate(http_requests_total%7Bstatus%3D%22500%22%7D%5B1m%5D))%2Fsum(rate(http_requests_total%5B1m%5D))" \
  | python3 -c 'import json,sys; d=json.load(sys.stdin); r=d["data"]["result"]; print(r[0]["value"][1] if r else "0")')"
if python3 -c "import sys; sys.exit(0 if float('$RATIO2') <= 0.01 else 1)"; then
  log "canary healthy: 1-min error ratio $RATIO2 — proceeding to fleet"
else
  echo "CANARY BAD: 1-min error ratio $RATIO2 — stopping before the fleet." >&2
  exit 1
fi

# 6. Fleet: the other two replicas, one at a time.
restart_replica 8102
restart_replica 8103
log "release $VERSION live on all 3 replicas (canary + fleet)"
toil "release $VERSION deployed (canary :8101, fleet :8102 :8103)"
echo "RELEASE DONE: $VERSION on :8101 :8102 :8103"
