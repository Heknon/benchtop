---
title: The page that times out every few minutes
summary: Event pages hang for a few seconds every couple of minutes, then they're fine. The database team says eventdb is being hammered.
kind: incident
minutes: 12
stage: capstone
concepts: [cache-stampede, ttl-expiry]
assumes: [The stampede at expiry]
tools: [victoriametrics:dashboards, victoriametrics:explore]
console:
  examples:
  - SCAN 0 MATCH page:e1* COUNT 1000
  - TTL page:e1
  - TTL page:e17:venue
  - INFO stats
  - INFO keyspace
incident:
  duration_s: 900
  timeline:
  - at: 0
    load: 30
  - at: {min: 150, max: 420}
    fault: true
    set:
      web: {ttl_sync: true, ttl_s: 120}
hints:
- Line up the slow pages with `eventdb` queries and `web` cache misses on the dashboard. Do the spikes arrive at random, or on a regular beat?
- In the console, run `TTL` on several cached page parts across different events (`page:e1`, `page:e17:venue`) a few seconds apart. Notice anything about their remaining lifetimes?
- Compare the burst of `web` cache misses with the burst of `eventdb` queries. When a popular cached part expires, how many concurrent requests rebuild it at once?
quiz:
  questions:
  - id: start
    kind: time
    prompt: When did the pages start to hang? (to the minute)
    tolerance_s: 60
    hint: Look for the first burst of eventdb queries or cache misses on the dashboard.
  - id: cause
    prompt: What makes eventdb busy every couple of minutes?
    options:
    - {id: sync, label: "Every cached page part now expires at the same moment, and each request that misses queries eventdb"}
    - {id: eviction, label: "Redis evicts the page cache when memory fills, and the pages are rebuilt all at once"}
    - {id: db, label: "eventdb runs a maintenance job every two minutes and its queries slow down meanwhile"}
    - {id: trending, label: "The trending job reads every event every few minutes and fills eventdb's queue"}
    answer: sync
    explanation: >-
      `web` switched to caching each page part "until the next refresh", aligning
      every TTL to the next 2-minute wall-clock boundary. All 200 parts (40 events,
      5 parts each) now expire at the exact same second. At each boundary, every
      incoming page view misses and queries `eventdb`; because `eventdb` only runs
      four queries concurrently, its queue backs up and pages stall for several
      seconds until the cache refills. In production you confirm this by running
      `TTL` on unrelated keys (they count down in lockstep) and checking `INFO
      stats` (`evicted_keys` stays flat while `keyspace_misses` spikes on a fixed
      period). Adding database replicas only masks the symptom; the fix is adding
      random TTL jitter so keys expire gradually instead of together.
  - id: mechanism
    prompt: Why does a burst of misses become a pile of identical eventdb queries?
    options:
    - {id: nolock, label: "Nothing makes later requests wait for the first rebuild, so each one queries eventdb for the same page"}
    - {id: lazy, label: "Redis deletes expired keys lazily, so web reads stale data and queries eventdb to correct it"}
    - {id: pool, label: "web's Redis pool runs out of connections at the boundary and falls back to eventdb"}
    - {id: retry, label: "Redis times out under the load and web's client retries each miss against eventdb"}
    answer: nolock
    explanation: >-
      Uncoordinated cache-aside rebuilds on every miss: when dozens of concurrent
      requests miss on the same expired key, every one of them runs the same
      `eventdb` query—a classic cache stampede (thundering herd). You see this in
      metrics when `gigtix_eventdb_queries_total` spikes at the same rate as
      `gigtix_web_cache_misses_total` even though only a handful of hot events
      expired. The permanent fix layers defenses: jitter TTLs so keys expire apart,
      coordinate rebuilds so only one request queries the database (e.g. a short
      `SET rebuild:<key> NX PX` lock while other requests wait briefly or serve
      stale data), or refresh hot keys early before expiry. Before this change,
      gigtix used both TTL jitter and single-flight rebuild locking.
  - id: evidence
    kind: query
    backend: victoriametrics
    language: metricsql
    prompt: Write a query that shows eventdb's busiest moment over the last 10 minutes, in queries per second over 30-second windows.
    must_include: [gigtix_eventdb_queries_total]
    must_match:
    - {pattern: "rate\\(|increase\\(", message: "`gigtix_eventdb_queries_total` counts every query since gigtix started; take a `rate` over 30 seconds to get queries per second."}
    - {pattern: "_over_time\\(", message: "One instant shows what eventdb does right now, which may be a quiet moment. Take the maximum of the rate over the last 10 minutes (a subquery such as `[10m:15s]`)."}
    mistakes:
    - {pattern: "(rate|increase)\\([^)]*\\[\\d+m\\]", message: "A window of a minute or more spreads each burst over the quiet time around it. Use 30-second windows, as asked."}
    expect:
      value: {gt: 12, lt: 300}
    hint: "Take the 30-second rate of eventdb queries, then its maximum over 10 minutes; a subquery (`[10m:15s]`) evaluates the rate at many moments."
    placeholder: max_over_time(sum(rate(...[30s]))[10m:15s])
    explanation: >-
      Before the change, `eventdb` answered a steady 1 to 2 queries per second. Now
      it sits idle between boundaries and absorbs 15 to 20 queries per second for
      roughly 30 seconds at each 2-minute mark. A multi-minute average hides those
      spikes; `max_over_time` over a 30-second rate subquery captures the true peak.
sources:
- "docs/evidence/client_patterns.py"
- "scenarios/gigtix/app.py#page_ttl"
- "scenarios/gigtix/app.py#rebuild"
- "metric:gigtix_eventdb_queries_total"
- "metric:gigtix_web_cache_misses_total"
---

**#web, 11:30**: *"Event pages hang for a few seconds every couple of minutes,
then they're fine again. The database team says eventdb is being hammered and
wants to add replicas. A caching change and a new venue feed both went out this
week."*

In normal operation, each event page is assembled from five cached fragments
(event details, seat map, line-up, venue, and reviews) stored in Redis under
`page:<event>[:part]`. On a cache hit, `web` serves the fragment straight from
Redis; on a miss, `web` queries `eventdb` (which answers in 40 to 80 ms, four
concurrent queries at a time) and writes the result back to Redis with a TTL.

## How to investigate

- **Correlate latency, misses, and database load**: Open the *gigtix* dashboard
  in **Grafana** and line up page latency (`gigtix_page_duration_seconds`),
  cache hits and misses (`gigtix_web_cache_misses_total`), and database load
  (`gigtix_eventdb_queries_total`). Check whether the spikes happen at random
  or on a fixed rhythm, and whether misses precede or follow the database load.
- **Keep query windows tight in Explore**: Multi-minute averages smooth short
  bursts into the quiet intervals around them. Use short windows (such as `30s`)
  on `gigtix_eventdb_queries_total` and `gigtix_web_cache_misses_total` so brief
  spikes stay sharp.
- **Inspect cached keys and TTLs in the console**: `SCAN 0 MATCH page:e1* COUNT
  1000` lists one event's fragments, and `TTL <key>` shows how many seconds a
  key has left—compare TTLs across different events and fragments. `INFO stats`
  and `INFO keyspace` also help distinguish normal expiry from memory eviction.

## Your job

1. Press **Start incident**. gigtix runs normally for a few minutes before
   something changes; the incident runs for 15 minutes.
2. Determine **when** pages started hanging, **what** hammers `eventdb` every
   couple of minutes, and **why** a burst of misses turns into so many queries.
3. Prove your finding with a MetricsQL query in **Explore**.
