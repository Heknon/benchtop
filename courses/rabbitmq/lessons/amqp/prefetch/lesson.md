---
title: Prefetch and fair dispatch
summary: Limit how many unacked messages each consumer holds, so a slow worker can't hoard the queue.
kind: code
minutes: 8
sources:
- "metric:rabbitmq_channel_prefetch"
- "course/evidence/amqp_basics.py"
concepts: [prefetch, consumer-utilisation]
assumes: [Manual acks survive a crash]
runtime: {timeout: 30}
broker:
  setup:
    queues:
    - {name: jobs}
    publish:
    - {routing_key: jobs, count: 200, json: {id: "job-{n}", seq: "{n}"}}
checks:
- id: prefetch
  type: events
  title: Both consumers set a prefetch between 1 and 20
  event: consumer.created
  where: {queue: jobs, prefetch_count: {gte: 1, lte: 20}}
  count: {min: 2}
  hint: "Call `channel.basic_qos(prefetch_count=10)` on each channel *before* `basic_consume`. 0 means unlimited."
- id: unacked
  type: peak
  title: "`jobs` never had more than 40 messages unacked at once"
  queue: jobs
  unacked: {max: 40}
  hint: >-
    Without a prefetch the broker pushes every ready message to whichever
    consumer is subscribed, as fast as it can. Whoever subscribes first can be
    handed all 200, and sits on them while the other worker has nothing.
- id: all
  type: ledger
  title: All 200 jobs were done, each once
  applied: {count: 200, each_once: true}
- id: empty
  type: messages
  title: "`jobs` is empty at the end"
  queue: jobs
  count: {max: 0}
hints:
- "Each worker has its own connection and channel; set the prefetch on both."
- "With prefetch 10, the slow worker holds at most 10 jobs; the fast one keeps taking the rest as it acks."
---

RabbitMQ **pushes** messages to consumers rather than waiting for consumers
to ask for one at a time. That raises an immediate question: if a queue has
10,000 ready messages and two workers connect, how many should the broker
push to each worker before waiting for acknowledgements?

That limit is the **prefetch count**, configured with `basic.qos`:

```python
channel.basic_qos(prefetch_count=10)
```

Call `basic_qos` on each consumer's channel **before** calling `consume()`
or `basic_consume()`.

### Why unlimited prefetch (`0`) breaks fair dispatch

By default, `prefetch_count` is **`0` (unlimited)**. RabbitMQ pushes every
ready message immediately to whichever consumers are connected right now,
without waiting to see how fast each one actually works:

```text
  prefetch = 0 (unlimited)        prefetch = 10 (bounded)
  [ jobs ] ==200==> slow worker   [ jobs ] -10-> slow worker
           ---0---> fast (idle!)           -10-> fast (keeps
                                                 pulling!)
```

Two bad things happen without a prefetch:

1. **Starvation and slow draining.** Whichever consumer subscribes first can
   be handed the entire backlog—or a slow worker gets half the queue piled
   up **unacked** in its client buffer. Once the fast worker finishes its
   share, it sits idle because the remaining messages are locked up as
   unacked on the slow worker. Adding more workers doesn't help either.
2. **Client OOM crashes.** Pushing hundreds of thousands of messages into a
   single worker's RAM can OOM-kill the process, forcing RabbitMQ to requeue
   and redeliver the entire pile.

### Choosing a prefetch value

| Prefetch | Behavior |
|---|---|
| `0` (default) | Unlimited: broker dumps the queue into client buffers. Avoid in production. |
| `1` | Strictly one message in flight per consumer: maximally fair, but every message stalls for a full network round trip before the next arrives. |
| `10`–`300` | Sweet spot for most workloads: keeps the network pipeline full while capping unacked messages per worker. |

A practical starting rule is:

`prefetch ≈ (messages/sec per consumer) × (network RTT in seconds) × 2`

Then measure instead of guessing: in the Management UI, check the queue's
**consumer utilisation**. If it's well below 100% while the queue has a
backlog, your workers are waiting on the network and need a slightly higher
prefetch.

> [!WARNING]
> Setting a prefetch only limits **manual-ack** consumers. With
> `auto_ack=True`, RabbitMQ ignores `prefetch_count` completely because
> messages are never in the unacked state.

## Try it

The lab pre-loaded 200 jobs into queue `jobs`. The starter launches two
worker threads concurrently: `fast` (5 ms per job) and `slow` (50 ms per
job), each with its own connection and channel.

Click **Run** first as-is and read the final line of output: with no
prefetch, whichever worker subscribes first grabs every job (and `jobs`
spikes to 200 unacked). Add `channel.basic_qos(prefetch_count=...)` (between
1 and 20) in `worker()` before `channel.consume(...)` so both workers share
the load proportionally to their speed.

