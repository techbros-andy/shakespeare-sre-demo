# shakespeare-sre-demo

One small service to practise every idea in Google's SRE book on — the
service from Chapter 2 of the book: find where a word is used throughout
all of Shakespeare's works.

This repo is the demo service for the Dibya Debugs SRE guide
("The Complete SRE Guide, Explained Slowly"). It is also the viewer's
practice service from Chapter 15: clone it, run it, break it, fix it.

## What it is

- `shakespeare/indexer.py` — the batch indexer (our small version of the
  book's MapReduce): reads the text, splits into words, sorts, writes
  `index.json` (word → play/act/scene/line).
- `shakespeare/frontend.py` — the search frontend: `/`, `/search?q=<word>`,
  `/healthz`, `/varz` (Borgmon format), `/metrics` (Prometheus),
  `/debug/state` (recent requests + histograms).
- `shakespeare/proxy.py` — the tiny load balancer on :8100.
- `shakespeare/supervisor.py` — the watchdog that restarts a crashed
  replica (the system that heals itself).
- `rig/traffic.py` — the traffic generator (the "people"), ~8 QPS.
- `rig/prober.py` — the black-box prober (the outside view).
- `control/control.py` — the demo control surface ("the rig"): live
  error-budget page, week-bar, simulated pager, failure injection.
- `prometheus/` — Prometheus + Alertmanager configs and the alert rules.
- `deploy.sh` — the release pipeline: commit → build → test → canary → fleet.
- `SLO.md` — the SLO document. `rota.md` — the on-call rota.
- `docs/` — postmortem template and incident docs.

## Run it

```bash
cd ../            # the demo/ directory next to this repo
./setup.sh        # downloads binaries, fetches the text, builds the index,
                  # starts the stack, verifies the gates
./start.sh        # start the core stack (no Grafana — memory)
./start-grafana.sh  # start Grafana when a chapter needs the dashboard
./stop.sh         # stop everything
```

Service: http://127.0.0.1:8100 — search "to be".
Control: http://127.0.0.1:8199 — budget, week-bar, pager, failure injection.
Prometheus: http://127.0.0.1:9090. Alertmanager: http://127.0.0.1:9093.
Grafana: http://127.0.0.1:3000/d/sre-golden-signals (anonymous viewer).

## The text

First choice is Project Gutenberg's Complete Works (public domain).
Gutenberg has been returning 503 since 2026-11-28, so the setup falls
back to a labelled subset of 4 plays from shakespeare.mit.edu
(Hamlet, Macbeth, Romeo and Juliet, A Midsummer Night's Dream).
The search page says which one is running.

## The eight responsibilities (Ch 1)

Availability, latency, performance, efficiency, change management,
monitoring, emergency response, capacity planning — each one is a
chapter of the guide, and each one has a real artifact in this repo.

## Practise checklist (Ch 15)

- [ ] Run the service. Search a word. Watch the traffic counter move.
- [ ] Read `SLO.md`. Change one SLO target and say what breaks.
- [ ] Open the Grafana dashboard. Name the four golden signals, live.
- [ ] Kill a replica from the control surface. Watch the supervisor heal it.
- [ ] Inject a failure. Watch the alert go PENDING → FIRING → pager.
- [ ] Do a release with `deploy.sh`. Watch the canary, then the fleet.
- [ ] Write a postmortem for an incident you caused, without blame.
- [ ] Run the Wheel of Misfortune: re-enact an old incident, timed.
- [ ] Delete dead code (`_unused_legacy_lookup` in frontend.py) and
      watch the tests stay green. Negative lines of code.
- [ ] Lower the SLO target in the config and silence a noisy alert —
      the Bigtable move, on your small service.
