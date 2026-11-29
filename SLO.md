# SLO document — Shakespeare search service

The three shapes of Chapter 4: the SLI (the gauge), the SLO (the speed
limit), the SLA (the fine). This file is the real document, shown on
screen in the guide.

## Service

Shakespeare search: find where a word is used throughout Shakespeare's
works. 3 frontend replicas behind a load balancer on 127.0.0.1:8100.

## SLIs (what we measure)

| SLI | Definition |
|---|---|
| Availability | Successful search requests / total search requests, as seen by the black-box prober and by `http_requests_total` |
| Latency | Search request duration, from the Prometheus histogram (`http_request_duration_seconds_bucket`, endpoint `/search`) |
| Freshness | Index age: the index is rebuilt when the text changes; the batch indexer run is logged |
| Durability | The index file exists and parses (`index.json` integrity check at startup) |

## SLOs (the targets)

| SLI | SLO target | Window |
|---|---|---|
| Availability | **99.9%** of searches succeed | rolling 30 days (demo shows the last 1 h of demo traffic on the budget page) |
| Latency | **99% of searches < 100 ms** | rolling 7 days |
| Latency | **99.9% of searches < 500 ms** | rolling 7 days |

Error budget: 0.1% = **43.2 minutes per month**. When the budget is
gone, releases freeze — the deploy script refuses to ship.

Internal vs advertised (Ch 4): the internal target is 99.95%
availability; the advertised target is 99.9%. The tighter internal
target is the alarm margin — we fix things before users ever see it.

## SLA (the fine)

None. This is a demo service with no paying customers, so there is no
contractual penalty. The consequence of missing the SLO is the one the
book describes: releases freeze until the budget recovers, and the miss
is written up in a postmortem.

## Choosing SLIs by service type (Ch 4)

- Frontend (this service): availability, latency, throughput.
- Index store (`index.json`): latency, availability, durability.
- Batch indexer: throughput, end-to-end latency.

## Capacity note (Ch 14)

Load-tested breaking point is written here when measured: _to be filled
in live during the Chapter 14 load test_. The queue guidance is 50%:
keep the queue under half full, or latency grows faster than throughput.
