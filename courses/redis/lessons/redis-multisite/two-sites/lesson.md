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

Your ticketing app just expanded to a second region. Application servers now run in site B, close to the new customers, while the Redis primary still lives in site A. Between the two regions sits a WAN link with a 40 ms one-way delay — 80 ms for every round trip.

When every Redis command crosses that link, a read-heavy workload falls apart. Two hundred sequential `GET` calls at 80 ms each add up to 16 seconds of pure network wait, even though Redis itself executes each command in microseconds.

Open-source Redis addresses cross-region reads with a **local replica**. Site A keeps the primary; site B runs a replica following site A over the WAN (`REPLICAOF host port`). Because a replica holds a full copy of the dataset in memory, services in site B can serve reads locally at sub-millisecond latency while sending writes across the WAN to the primary:

```text
         site B (your app)            site A (primary)
  +-------------------------+    +-------------------------+
  | service -- INCR ------->|    | primary                 |
  |   |       (40 ms x 2)   |    |   |                     |
  |   | GET (~0 ms)         |    |   | async replication   |
  |   v                     |    |   | (150 ms one-way)    |
  | replica <---------------+----+---+                     |
  +-------------------------+    +-------------------------+
```

Splitting reads and writes is not free: Redis replication is **asynchronous**. Site A applies a write and acknowledges it to the caller immediately, then streams the command to site B in the background. Site B always trails site A by at least the replication link's one-way delay, plus any queuing backlog under heavy write load.

That lag creates a classic **read-your-own-writes** anomaly. A customer buys a ticket (an `INCR` sent to site A), gets a confirmation, and immediately refreshes the event page (a `GET` served by site B). If the replication stream has not caught up yet, the customer sees the old state from before their purchase. Measuring replication lag tells you how wide that stale-read window is — and which reads are safe to send to a local replica versus which ones must pay the WAN round trip to the primary.

| Environment variable | What it is |
|---|---|
| `SITE_A_URL` | Site A's Redis (primary), 40 ms each way from your program |
| `SITE_B_URL` | Site B's Redis (replica of site A), local to your program |

## Measuring real replication lag

You can wire up two `redis-py` clients from those environment variables — one for writes to `primary` (`SITE_A_URL`) and one for local reads from `local` (`SITE_B_URL`):

```python
primary = redis.Redis.from_url(os.environ["SITE_A_URL"], decode_responses=True)
local = redis.Redis.from_url(os.environ["SITE_B_URL"], decode_responses=True)
```

To measure end-to-end lag as a client in site B experiences it, write a unique marker to `lag:probe` on `primary`, start a timer the moment `SET` returns, and poll `local` until that marker appears. Notice what you are timing: the gap between *when the caller knows a write succeeded* and *when the local replica reflects it*.

## Try it

`main.py` runs in site B. It serves 200 gig page views (`GET gig:N`), records 20 ticket sales (`INCR sold:gig:N`), and probes replication lag (`lag:probe`). Right now every command goes to `primary`, so the script spends roughly 20 seconds waiting on the WAN.

Update `main.py` so that:

1. A second client connects to `SITE_B_URL` and handles all 200 `GET gig:N` page views.
2. All 20 `INCR sold:gig:N` ticket sales stay on `primary` (`SITE_A_URL`).
3. The lag probe writes `marker` to `primary`, then polls the site B client until `lag:probe` matches `marker`, reporting `lag_ms` in the final JSON line.

### What to look for

In **Commands**, every `GET gig:*` should land on `site-b` and every `INCR sold:*` on `site-a`. Total runtime should drop from ~20 seconds to around 2 seconds (the 20 writes still cross the WAN at ~80 ms each, while the 200 reads finish almost instantly).

Expect `lag_ms` to land around 110 ms. That number is not an accident: the replication stream takes 150 ms to reach site B, while site A's `OK` reply already spent 40 ms travelling back to your program before `t0` was recorded (`150 - 40 = 110 ms`). Under real production traffic, any replication backlog adds directly on top of that baseline.

## Common traps

- **Sending writes to the local replica.** By default (`replica-read-only yes`), a replica rejects every mutating command with `READONLY You can't write against a read only replica`, which `redis-py` raises as `redis.ReadOnlyError`. Keep writes pinned to the primary client.
- **Polling the primary for the lag probe.** Site A applies its own write before replying `OK`, so polling `primary.get("lag:probe")` succeeds immediately and measures a round trip rather than replication lag.
- **Trusting `INFO replication` for sub-second lag.** `master_last_io_seconds_ago` has 1-second granularity and only tracks the last heartbeat or byte received — it reports `0` even when a cross-region replica is 150 ms behind.

