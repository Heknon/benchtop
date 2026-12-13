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

A cross-region replica buys you fast local reads, but the real test comes when the primary's region disappears. Site A is capturing a payment every 10 ms while site B trails it over a 300 ms WAN link. Suddenly, site A drops off the network — its machines may still be running, or the power may be out, but nothing outside region A can reach it.

To keep taking payments, you have to fail over to site B. At the moment the outage hits, two realities govern what happens next:

1. **Site B does not promote itself.** A replica whose primary vanishes keeps serving stale reads and refuses every write with `READONLY`. Open-source Redis performs no automatic cross-region promotion on its own (Sentinel can automate failover only if a quorum runs in a third region; **Choosing a topology** covers that trade-off). Promoting site B requires an explicit `REPLICAOF NO ONE`, which disconnects it from the dead primary and turns it into a writable primary.
2. **Replication lag is your RPO window.** Because site A replied `OK` to each payment before streaming it across the 300 ms WAN, every payment still in flight when the link went dark never reaches site B. Promoting faster cannot recover bytes that never crossed the wire.

```text
t=3.10 s  site A: SET payment:271 -> OK (acked to caller)
t=3.11 s  site A: SET payment:272 -> OK (acked to caller)
t=3.12 s  site A unreachable; replication stream carrying
          payment:240..272 is lost in flight over the WAN
t=3.40 s  site B: REPLICAOF NO ONE -> becomes primary
          (payments 240..272 are permanently missing)
```

Notice how much data you lose: roughly `write_rate × replication_lag`. Neither site A (unreachable) nor site B (which never saw the missing writes) can tell you how many acknowledged payments vanished. Measuring the loss requires comparing the new primary against an external record of what you confirmed to callers — here, the `acked` list standing in for a payment gateway's ledger.

| Environment variable | What it is |
|---|---|
| `SITE_A_URL` | Site A, the primary at the start of the run |
| `SITE_B_URL` | Site B, a replica of site A over a 300 ms WAN |

## Checking the link and promoting

Before promoting a replica in an outage runbook, verify that the replica itself agrees the primary is unreachable (`master_link_status` is `"down"`), then issue `REPLICAOF NO ONE`:

```python
link = site_b.info("replication")["master_link_status"]
site_b.replicaof("NO", "ONE")
```

Once promoted, site B's `INFO replication` role switches from `slave` to `master`, and you can query it with batched `MGET` calls to see which keys from `acked` actually survived.

## Try it

`main.py` captures a payment (`SET payment:N captured`) every 10 ms on `site_a` and appends each acknowledged key to `acked`. Two to four seconds in, site A is cut off from the network and the write loop breaks on `ConnectionError` / `TimeoutError`.

Leave the write loop unchanged. After it exits:

1. Check `site_b.info("replication")["master_link_status"]` to confirm site B lost contact with site A.
2. Promote `site_b` with `site_b.replicaof("NO", "ONE")`.
3. Count how many keys in `acked` exist on `site_b` (`kept`) and how many are missing (`lost = len(acked) - kept`).
4. Print the final JSON line with `acked`, `kept`, and `lost`.

### What to look for

Run your solution a few times. `lost` varies slightly from run to run but consistently lands in the tens (typically 10 to 50 payments): at 100 writes/second across a 300 ms replication delay, that is the exact slice of acknowledged payments still crossing the WAN when site A went dark.

Once all checks pass, two quick experiments make the RPO trade-off concrete (the grader checks the starter loop as given, so expect `lost` to fail while testing these):

- **Lower the write rate:** change `time.sleep(0.01)` to `0.05`. `lost` shrinks to a handful — not because failover improved, but because fewer writes were in flight during the 300 ms window.
- **Pay for synchronous confirmation:** add `site_a.wait(1, 1000)` after each `SET`. `WAIT` blocks until at least one replica acknowledges the write, dropping `lost` to `0` — at the cost of adding a full WAN round trip to every single payment. **Choosing a topology** weighs when that latency cost is worth paying.

## Common traps

- **Assuming acknowledged means replicated.** On an asynchronous link, `SET` returning `OK` only means the primary applied the command in memory. Site B only holds what had already crossed the WAN.
- **Counting the failed `SET` as lost data.** The payment that raised `ConnectionError` or `TimeoutError` was never appended to `acked` and never confirmed to the customer. The real data loss hides in the writes that *succeeded* just before the cut.
- **Promoting without fencing the old primary.** Here site A is isolated from everything. In a partial network partition where some clients can still reach site A, those clients keep writing to the old primary while others write to the promoted site B. When site A later reconnects as a replica of site B, it wipes its divergent writes (covered in **Bookings gone after the failover**). Production runbooks fence or drain traffic from site A before running `REPLICAOF NO ONE` on site B.

