---
title: Events that never arrive
summary: A notifier misses every event published while it restarts. Find out what pub/sub promises, and move the events to a stream it can resume from.
kind: code
minutes: 9
stage: failure
concepts: [pubsub, keyspace-notifications]
assumes: [Orders as a stream]
sources:
- "target/redis/src/pubsub.c#publishCommand"
- "target/redis/src/notify.c#notifyKeyspaceEvent"
- "target/redis/redis.conf"
- "docs/evidence/streams_pubsub.py"
runtime: {timeout: 30}
redis:
  topology: standalone
checks:
- id: all
  type: value
  title: Every one of the 100 paid orders was notified
  key: notified
  length: 100
  hint: "How many events did the starter publish while nobody listened? PUBLISH tells you."
- id: once
  type: value
  title: No customer was notified twice
  key: "notifications:sent"
  equals: 100
  hint: "A new session that starts from the beginning of the stream notifies everyone again."
- id: kept
  type: commands
  title: The events were stored where a reader can come back for them
  cmd: [XADD, LPUSH, RPUSH]
  count: {min: 100}
  hint: Keyspace notifications are delivered over pub/sub too, with the same promise.
- id: resumed
  type: commands
  title: The notifier read them back from Redis
  cmd: [XREAD, XREADGROUP, LMOVE, BLMOVE, RPOP, BRPOP, LPOP, BLPOP]
  count: {min: 2}
- id: report
  type: report
  title: Your run reports 100 of 100 notified
  json: {published: 100, notified: 100}
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "Run the starter: it prints how many events were published while nobody listened, and what PUBLISH returned for them."
- "A stream keeps each entry until it is trimmed, and a reader asks for entries after an id."
- "The second session can't know where the first stopped unless that is stored somewhere that outlives the process: a key, or a consumer group."
---

Checkout announces every paid order with `PUBLISH orders:paid order-17`. A notification service subscribes to `orders:paid` and sends a push alert saying "your tickets are ready". In local testing it works without a hitch. In production, every time you deploy the notifier, a handful of customers never get their alert—and nothing logs an error: not checkout, not the notifier, and not Redis.

### What pub/sub actually promises

Redis **pub/sub** is fire-and-forget. When a producer calls `PUBLISH`, Redis immediately pushes the message into the TCP output buffers of whichever clients are subscribed *at that exact instant*—and keeps nothing in memory.

- If no subscriber is connected (even for 400 milliseconds during a deploy), `PUBLISH` returns `0` and the message disappears forever.
- Even when a subscriber *is* connected, if it reads slower than messages arrive, its server-side output buffer hits `client-output-buffer-limit pubsub` (by default `32mb` hard limit, or `8mb` sustained for 60 seconds). Redis disconnects the slow subscriber to protect server memory, dropping every buffered message.

That makes pub/sub a great fit for ephemeral signals that are stale a second later and safe to miss: "user is typing" indicators, live dashboard ticks, or best-effort cache invalidation hints. It is the wrong tool for any event that *must* be handled.

> [!NOTE]
> **Keyspace notifications** (`notify-keyspace-events`, disabled by default) publish events when keys are modified or expire—but they run over the exact same pub/sub transport, with the same at-most-once delivery. Expired-key notifications are also emitted lazily when Redis happens to notice the expiry, not at the exact millisecond the TTL hits zero.

### Persisting events and resuming after a restart

To survive deploys and restarts, the event log and the reader's position both have to outlive the notifier process:

```text
Pub/sub (fire-and-forget):
  PUBLISH -> [connected subscribers now]  (0 online = lost)

Stream + saved cursor:
  XADD -> orders:paid [40, 41, 42, 43]
  notifier restarts -> GET notifier:last_id ("40")
                    -> XREAD after "40" -> 41, 42, 43
```

You have two clean ways to track the reader's position in Redis:

1. **A stream plus a cursor key:** the producer appends with `r.xadd("orders:paid", {"order_id": order_id}, maxlen=10000, approximate=True)`. On startup, the notifier loads `last_id = r.get("notifier:last_id") or "0"`, calls `r.xread({"orders:paid": last_id}, count=..., block=500)`, and writes `r.set("notifier:last_id", entry_id)` *after* `notify()` finishes each order.
2. **A stream with a consumer group:** `XGROUP CREATE` + `XREADGROUP` + `XACK`, letting Redis track the group's cursor and pending entries for you.

Either way, when the new notifier process boots after a deploy, it picks up immediately after the last order the previous process handled—zero missed orders and zero duplicate notifications.

## Common traps

- **Storing `last_id` only in a Python variable.** A restarted process starts with a blank slate: resuming from `"$"` skips everything published during the restart, while resuming from `"0"` notifies every customer a second time.
- **Saving `last_id` *before* calling `notify()`.** If the process dies right after `r.set("notifier:last_id", entry_id)` and before `notify()`, the next session skips that order.
- **Reading more than `limit - handled` entries in one `xread` batch.** If `session()` stops after `limit` events, make sure `count` does not overshoot `limit - handled` or you will either process extra entries or drop the unread tail of the batch.

## Try it

`main.py` runs a publisher thread that emits 100 paid orders (`order-0` through `order-99`) while the notifier runs in separate spawned processes (`session()`). After 30 events, the first notifier exits, sleeps 0.4 seconds to simulate a deploy, and a brand-new process starts to finish the remaining events.

Right now, `publish()` uses `r.publish(...)` and `session()` subscribes with `r.pubsub()`, dropping dozens of orders during the deploy gap. Update `publish()` and `session()` so that:

1. `publish()` appends each order to a stream (for example `orders:paid` with a `maxlen` cap) instead of calling `PUBLISH`.
2. `session()` reads from that stream and persists its progress in Redis (a cursor key or consumer group) so the second process resumes right where the first stopped.
3. All 100 orders are notified exactly once. Leave the runner block at the bottom of `main.py` unchanged.

### What to look for

Run the starter first to see how many events were published while nobody was listening. After your fix, the final JSON line reports `{"published": 100, "notified": 100}`, `notifications:sent` equals `100`, and the Commands tab shows the second process resuming right after the first process's last entry ID.

