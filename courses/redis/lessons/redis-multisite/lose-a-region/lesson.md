---
title: Losing a region
summary: Site A drops off the network while it takes payments. Promote site B's replica, and count the acknowledged payments the promotion lost.
kind: code
minutes: 9
stage: failure
concepts: [cross-site-replica, topology-choice]
assumes: [Two sites, one primary]
sources:
- "docs/evidence/multisite.py"
- "target/redis/src/replication.c#replicaofCommand"
runtime: {timeout: 40}
redis:
  topology: sites
  sites: {mode: replica, delay_ms: 300}
  events:
  - {op: cut, node: site-a, at: [2, 4], note: "site A is unreachable"}
checks:
- id: cut
  type: events
  title: Site A dropped off the network while your program ran
  kind: cut
  count: 1
- id: promoted
  type: info
  title: Site B was promoted and accepts writes
  node: site-b
  section: replication
  field: role
  equals: master
  hint: "A replica stays a replica when its primary disappears; it keeps serving stale reads and refuses writes. Someone has to send it `REPLICAOF NO ONE`."
- id: acked
  type: report
  title: "`acked` is the number of payments site A acknowledged"
  compare:
    acked: {commands: {cmd: SET, args: ["~^payment:"], node: site-a, err: none}, tolerance: 1}
  hint: "Count a payment only once `SET` has returned on site A."
- id: kept
  type: report
  title: "`kept` is the number of those payments site B has"
  compare:
    kept: {keys: "payment:*", node: site-b, tolerance: 1}
  hint: "Ask site B, after the promotion, which of the acknowledged keys it holds (`MGET` or `EXISTS` in batches)."
- id: lost
  type: report
  title: "`lost` counts the acknowledged payments that did not survive"
  json: {lost: {min: 5}}
  hint: "Replication is asynchronous: site A acknowledged the last few hundred milliseconds of payments before they crossed the WAN. `lost` is `acked - kept`."
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "After the write loop ends, `site_b.info('replication')['master_link_status']` says whether site B can still reach site A."
- "redis-py sends `REPLICAOF NO ONE` with `site_b.replicaof('NO', 'ONE')`."
- "Keep the list of keys site A acknowledged; after the promotion, `MGET` them from site B in batches and count the ones that are not `None`."
---

Site A holds the primary and takes every payment. Site B has a replica 300 ms away. Then
site A's region drops off the network: its servers may be running, but nothing outside it
can reach them. The service has to carry on from site B.

Two things are true at that moment, and neither is visible without looking:

- **Site B is still a replica.** A replica whose primary has gone keeps serving the data it
  has and refuses writes. Open-source Redis promotes nothing by itself across sites (Sentinel
  can, if it runs in a third place; see **Choosing a topology**). The manual step is
  `REPLICAOF NO ONE`: stop following, become a primary.
- **Site B does not have everything site A acknowledged.** Site A answered `OK` to each
  payment as soon as it applied it, then put it on the replication stream. Whatever was still
  crossing the WAN when the region went is gone.

```text
t=3.10 s  site A: SET payment:271 -> OK
          (acknowledged to the customer)
t=3.11 s  site A: SET payment:272 -> OK
t=3.12 s  site A unreachable; the stream carrying
          payment:240..272 never reaches site B
t=3.40 s  site B: REPLICAOF NO ONE
          (site B is the primary now)
```

How much is lost depends on the write rate and the WAN delay, not on how quickly someone
promotes site B: a promotion cannot bring back bytes that never arrived. The only number
that tells you is the difference between what you acknowledged and what the new primary
holds, so your system needs a record of acknowledged writes that does not live in the
Redis you just lost (here, the payment provider's own list).

| Environment variable | What it is |
|---|---|
| `SITE_A_URL` | site A, the primary at the start of the run |
| `SITE_B_URL` | site B, a replica of site A over a 300 ms WAN |

### The task

`main.py` captures a payment every 10 ms on site A and keeps the list of payments site A
acknowledged. Two to four seconds in, the lab cuts site A off. After the write loop ends:

1. confirm from site B that its link to site A is down;
2. promote site B;
3. count how many acknowledged payments site B has (`kept`) and how many it does not
   (`lost`).

Leave the write loop as it is. Print one JSON line with `acked`, `kept` and `lost`.

## Common traps

- **Assuming the replica has what the primary acknowledged.** It has what had *arrived*.
  On a WAN that is hundreds of milliseconds behind.
- **Counting only the failed writes as lost.** The write that raised `ConnectionError` was
  never acknowledged; the loss is in the writes that succeeded.
- **Promoting without fencing the old primary.** Here site A is unreachable from everyone.
  If it is reachable from some clients, they keep writing to it, and those writes are lost
  when site A comes back as a replica (the incident **Bookings gone after the failover**).
  Runbooks cut site A off from clients before promoting site B.

## Try it

Add the promotion and the count, and run it a few times.

### What to look for

`lost` changes from run to run but stays in the same range: on this lab, between about 10
and 50 payments, roughly what site A acknowledges in the few hundred milliseconds the WAN
delays the stream.

Once the checks pass, two variations show what governs that number (the checks grade the
loop as given, so expect `lost` to fail with them):

- Change `time.sleep(0.01)` to `0.05`. `lost` drops to a handful: fewer writes were in
  flight, not a better failover.
- Add `site_a.wait(1, 1000)` after each `SET`. `WAIT` returns once the replica has
  confirmed the write, so `lost` is 0, but each payment now takes most of a second on this
  lab: a WAN round trip for the data and the replica's acknowledgement. **Choosing a
  topology** weighs that cost.
