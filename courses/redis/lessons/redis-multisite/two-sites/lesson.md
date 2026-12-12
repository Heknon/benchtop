---
title: Two sites, one primary
summary: A service in a second region reads from a local replica and writes across the WAN to the primary. Measure how far the replica trails.
kind: code
minutes: 7
stage: happy
concepts: [cross-site-replica]
assumes: [Stale reads from a replica]
sources:
- "target/redis/src/replication.c#replicaofCommand"
runtime: {timeout: 45}
redis:
  topology: sites
  sites: {mode: replica, delay_ms: 150}
  seed:
  - {gen: strings, pattern: "gig:{i}", value: "gig {i}: doors 19:30", count: 40}
  events:
  - {op: delay, node: site-a, ms: 40, note: "site B to site A: 40 ms each way"}
checks:
- id: reads-local
  type: commands
  title: Page reads were served by site B's replica
  cmd: GET
  args: ["~^gig:"]
  node: site-b
  err: none
  count: {min: 200}
  hint: "Every page view is a read. Site B holds a full copy of the data; reading there costs no WAN round trip."
- id: no-reads-a
  type: commands
  title: No page read crossed the WAN
  cmd: GET
  args: ["~^gig:"]
  node: site-a
  count: 0
- id: writes-a
  type: commands
  title: Ticket sales were written to site A, the primary
  cmd: [INCR, INCRBY]
  args: ["~^sold:"]
  node: site-a
  err: none
  count: {min: 20}
- id: no-writes-b
  type: commands
  title: No write was sent to the replica
  cmd: [SET, INCR, INCRBY, DEL]
  node: site-b
  count: 0
  hint: "A replica refuses writes (`READONLY You can't write against a read only replica`). Writes go to site A, whichever site the service runs in."
- id: probe
  type: commands
  title: The lag probe was read back from site B
  cmd: GET
  args: ["lag:probe"]
  node: site-b
  count: {min: 1}
  hint: "Lag is how long site B takes to show a write site A has acknowledged. Site A has its own write at once, so asking site A measures only the round trip."
- id: lag
  type: report
  title: "Your report gives the replication lag (`lag_ms`)"
  json: {lag_ms: {min: 40, max: 3000}}
  hint: "Start the clock when `SET` on site A returns, then poll site B until it returns the marker."
- id: fast
  type: duration
  title: The service finished within 8 seconds
  max_s: 8
  hint: "Each command to site A costs 80 ms here. 200 page views at 80 ms each take 16 s; served from site B they take well under a second."
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "Make a second client from `SITE_B_URL` and send the page reads (`GET gig:N`) there. The sales (`INCR`) stay on the client for `SITE_A_URL`."
- "For the lag, poll the site B client, not the site A one: `while local.get('lag:probe') != marker: time.sleep(0.005)`."
---

Your service has customers in a second region. Its Redis is in the first one, so every page
view crosses the WAN twice: a 40 ms hop each way here, more between continents. Most of
those calls are reads.

Open-source Redis's cross-site option is a **replica in the other region**. The primary
stays in site A; site B runs a replica that follows it over the WAN (`REPLICAOF host port`).
The replica answers reads locally and refuses writes, so a service in site B reads from its
own site and sends writes to site A:

```text
         site B                          site A
  +-------------------+           +-------------------+
  | service           |-- SET --->| primary           |
  |   | GET           |  40 ms    |                   |
  |   v               |           |                   |
  | replica           |<-- replication stream --------|
  +-------------------+  150 ms   +-------------------+
```

Replication is **asynchronous**. The primary acknowledges a write as soon as it has applied
it, then streams it to the replica. Site B therefore trails site A by at least the WAN's
one-way delay, plus whatever backlog the link has. A customer who buys a ticket (a write to
A) and reloads the page at once (a read from B) can see the page from before the purchase.
The lag is the number to know before deciding which reads may go to the local replica.

| Environment variable | What it is |
|---|---|
| `SITE_A_URL` | site A's Redis, the primary; 40 ms away from your program each way |
| `SITE_B_URL` | site B's Redis, a replica of site A, in the same site as your program |

### The task

`main.py` runs in site B. It serves 200 gig page views (`GET gig:N`), records 20 ticket
sales (`INCR sold:gig:N`), and then measures replication lag. Today everything goes to site
A, and the run takes about 20 seconds.

- Serve the page views from site B.
- Keep the sales on site A.
- Measure `lag_ms`: from the moment site A acknowledges a write until site B returns it.

Print one JSON line with `lag_ms`.

## Common traps

- **Writing to the local replica.** It answers `READONLY You can't write against a read only
  replica`; redis-py raises `ReadOnlyError`.
- **Measuring lag on the primary.** The primary has its own write at once; what you measure
  is a round trip, not lag.
- **Trusting `INFO replication` for lag.** `master_last_io_seconds_ago` counts whole seconds
  since the replica last heard from the primary; it reads 0 on a link that is 150 ms behind.

## Try it

Add a client for `SITE_B_URL`, point the page reads and the lag probe at it, and run.

### What to look for

In **Commands**, the `GET gig:*` rows should all be on `site-b` and the `INCR` rows on
`site-a`. The run should take a couple of seconds instead of twenty. `lag_ms` should be on
the order of the WAN delay: about 110 ms on this lab, because the replication stream takes
150 ms to reach site B and the acknowledgement already spent 40 of them travelling back to
your program. On a real WAN, add the link's backlog under load.
