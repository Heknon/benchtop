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

Checkout announces each paid order with `PUBLISH orders:paid order-17`, and the notifier
subscribes and pushes "your tickets are ready" to the customer's phone. Every deploy of
the notifier, some customers get nothing. Nobody sees an error: not checkout, not the
notifier, not Redis.

### What pub/sub promises

**Pub/sub** delivers a message to the clients subscribed to the channel *at that moment*,
and keeps nothing. `PUBLISH` returns how many subscribers received the message; with
nobody subscribed it returns 0 and the message is gone. From the evidence run:

```text
PUBLISH with no subscribers returns: 0
PUBLISH with one subscriber returns: 1
client_output_buffer_limit_disconnections before / after: (0, 1)
```

The last line is the other way messages disappear: a subscriber that reads too slowly
fills its output buffer (`client-output-buffer-limit pubsub 32mb 8mb 60` in
`redis.conf`), and Redis disconnects it, dropping what was queued.

That makes pub/sub right for messages that are worthless a moment later and harmless to
miss: "someone is typing", cache invalidation hints, live dashboards. It is wrong for
anything that must happen once per event.

**Keyspace notifications** (`notify-keyspace-events`, off by default: `""`) publish an
event when a key changes or expires, over the same pub/sub, with the same at-most-once
delivery. Expired events also arrive late: Redis sends them when it notices the expiry,
298 ms after a 200 ms TTL in the evidence run, and later on a busy server. They don't
help here.

### Events that wait for you

A stream keeps each entry until it is trimmed. A reader that was away asks for what came
after the last id it handled and gets everything it missed:

```text
pub/sub: PUBLISH -> [subscribers right now]  (none: dropped)
stream:  XADD -> orders:paid [.. 41 42 43 ..]
                         XREAD after 40 -> 41 42 43
```

The reader has to remember where it was in a place that survives a restart: a key holding
the last id, written after each event is handled, or a consumer group, which keeps that
position (and the pending entries) in Redis for you.

## Common traps

- **Keeping the last id in a variable.** A restart starts from scratch: from `$` it
  skips what was missed, from `0` it notifies everyone again.
- **Saving the position before the work.** A crash in between skips that event.
- **Switching to keyspace notifications.** Same delivery promise as PUBLISH.

## Try it

`main.py` publishes 100 paid orders while the notifier runs. After 30 events the notifier
restarts: each `session()` runs in a new process, so nothing in Python variables
survives it, and it is down for 0.4 s plus the time the new process takes to start.
Change `publish` and `session` so that all 100 orders are notified, each once.

### What to look for

The starter reports that dozens of events were published to nobody, and notifies fewer
than 100 orders. Yours notifies 100, and the Commands tab shows the second session's first
read starting after the last id the first session handled.
