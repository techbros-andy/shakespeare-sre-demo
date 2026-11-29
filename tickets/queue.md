# Ticket queue

Important-but-subcritical alerts land here as tickets (Alertmanager
`ticket` receiver posts to the control surface, which appends below).
Pages go to the simulated pager instead; everything else goes to the
dashboards. The three buckets of Chapter 10, for real.

_Cleared 3 resolved demo ticket(s) during the Chapter 5 recording (replica-down alerts from the hand-restart demos). Queue is empty and ready for the next alert._

## 2026-11-29T09:40:22 — ShakespeareReplicaDown

- Severity: ticket
- Status: resolved
- Summary: Shakespeare replica 8102 down
- Detail: The load balancer reports a replica unhealthy for over a minute.

## 2026-11-29T11:24:37 — ShakespeareHighLatency

- Severity: ticket
- Status: firing
- Summary: Shakespeare search p99 latency above 500 ms
- Detail: 99th percentile search latency is over half a second for 5 minutes. Important, not page-worthy: file a ticket.

## 2026-11-29T11:29:37 — ShakespeareHighLatency

- Severity: ticket
- Status: resolved
- Summary: Shakespeare search p99 latency above 500 ms
- Detail: 99th percentile search latency is over half a second for 5 minutes. Important, not page-worthy: file a ticket.
