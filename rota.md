# On-call rota — Shakespeare search service

Roles only — no invented personal names. A real team would put real
people in these slots; this demo uses role labels so nobody is presented
as a person who does not exist.

## Rotation

| Week | Primary | Secondary |
|---|---|---|
| 1 | primary-week-1 | secondary-week-1 |
| 2 | primary-week-2 | secondary-week-2 |
| 3 | primary-week-3 | secondary-week-3 |
| 4 | primary-week-4 | secondary-week-4 |
| 5 | primary-week-5 | secondary-week-5 |
| 6 | primary-week-6 | secondary-week-6 |
| 7 | primary-week-7 | secondary-week-7 |
| 8 | primary-week-8 | secondary-week-8 |

8 engineers minimum for a 24/7 rotation (the book's number). The rotation
is flat: every week carries the same load, so the median week has zero
incidents and the load is shared, not dumped on one person.

## Rules (from the book)

- On-call is capped at **25%** of an engineer's time.
- Response targets: **5 minutes** for user-facing pages, **30 minutes**
  for less time-sensitive issues.
- No more than **2 incidents per 12-hour shift**.
- If the pager will not stop, give the pager back: the team stops and
  fixes the alerting, because a pager that fires constantly is a bug in
  the system, not a property of the job.
- Handoff is explicit: "You are now the Incident Commander, okay?" —
  spoken, acknowledged, logged in the incident document.

## Escalation

Primary does not answer in 5 minutes → secondary is paged.
Secondary does not answer in 5 minutes → the rotation lead is paged.
The simulated pager in the demo (`/pager` on the control surface) is a
simulation, labelled on screen — it is not a real paging service.
