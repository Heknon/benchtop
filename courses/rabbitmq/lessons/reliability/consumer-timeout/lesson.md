---
title: Slow handlers and the consumer timeout
summary: A big prefetch with a slow handler gets your channel closed. Fix it without losing work.
kind: code
minutes: 8
sources:
- "target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#consumer_timeout"
- "course/evidence/spike2.py"
concepts: [consumer-timeout]
assumes: [Manual acks survive a crash]
runtime: {timeout: 40}
ledger: {latency_ms: 1200}
broker:
  setup:
    queues:
    - {name: reports}
    policies:
    - {name: report-timeout, pattern: "^reports$", definition: {consumer-timeout: 3000}}
    publish:
    - routing_key: reports
      count: 8
      json: {id: "rep-{n}"}
      properties: {content_type: application/json, message_id: "rep-{n}"}
checks:
- id: manual
  type: events
  title: The consumer still uses manual acks
  event: consumer.created
  where: {queue: reports, ack_required: true}
  hint: "Turning on `auto_ack` makes the timeout go away by acking before the work is done: a crash then loses the report."
- id: all-once
  type: ledger
  title: All 8 reports were generated, each once
  applied: {count: 8, each_once: true}
  hint: >-
    The broker times a delivery from the moment it sends it, not from when
    your handler picks it up. With a prefetch of 10, the last message waits
    behind nine slow ones.
- id: no-redelivery
  type: stats
  title: Nothing was redelivered
  redelivered: {max: 0}
  hint: A channel closed for a timeout requeues everything it held.
- id: exit
  type: exit
  title: The program finished without the broker closing its channel
  hint: "`ChannelClosedByBroker: (406, 'PRECONDITION_FAILED - delivery acknowledgement on channel 1 timed out...')` is the consumer timeout."
hints:
- "Each report takes 1.2 s and the timeout on `reports` is 3 s. How many can a consumer hold at once and still ack each one in time?"
- "`basic_qos(prefetch_count=1)`: the next message is delivered only after the previous one is acked."
---

If a buggy consumer grabs a message and hangs forever—stuck on a deadlocked
thread or a forgotten `basic_ack`—that unacked message stays pinned in broker
memory, prevents classic queues from reclaiming disk space, and is never
redelivered to healthy workers. To protect itself, RabbitMQ enforces a
**consumer delivery acknowledgement timeout**. When an unacked delivery sits
too long, the broker forcefully closes the channel with:

```text
PRECONDITION_FAILED - delivery acknowledgement on channel 1 timed out
```

Every unacked message on that channel is immediately requeued and redelivered,
often straight back to the same slow consumer—causing work to be duplicated
and triggering the exact same timeout all over again.

## The prefetch trap: when does the clock start?

The detail that catches most teams off guard is **when the timer begins**.
RabbitMQ starts the countdown the moment it **delivers** a message over the
wire—*not* when your handler loop picks it up. Messages waiting in your
client's prefetch buffer are already ticking.

```text
prefetch=10, handler=1.2 s, timeout=3.0 s:
t=0.0 s  broker sends msg 1..10 (all 10 clocks start!)
t=1.2 s  msg 1 acked
t=2.4 s  msg 2 acked
t=3.0 s  msg 3..10 TIME OUT -> channel closed!
```

A 1.2-second handler easily fits inside a 3-second timeout on its own. What
breaks it is **slow handler × large prefetch**: message #3 waits 2.4 seconds
in the local buffer before your code even sees it, leaving only 0.6 seconds
for 1.2 seconds of work.

## Configuring the timeout

| Setting | Scope | Default |
|---|---|---|
| `consumer_timeout` | `rabbitmq.conf` (whole node, in ms) | `1800000` (30 min) |
| `consumer-timeout` | policy key (per queue, in ms) | none (uses node default) |

RabbitMQ checks for expired deliveries on a periodic channel tick—every 60 s
by default (shortened to 2 s in this lab so you observe it quickly)—so in
production the actual cutoff is the configured timeout plus up to one tick.

> [!WARNING]
> Do not "fix" consumer timeouts by enabling `auto_ack=True`. Auto-ack tells
> the broker to forget messages the instant they are sent—disabling prefetch
> flow control and silently losing every buffered message if the consumer
> crashes.

## Try it

`reports` holds 8 report jobs, and a policy sets its `consumer-timeout` to
**3 seconds**. Each report takes about 1.2 seconds to generate. The starter
sets `prefetch_count=10`, so the broker closes its channel mid-run and
requeues unacked reports.

Adjust the consumer's QoS setting so that every report is generated **once**
with zero redeliveries and no channel closures, while keeping manual acks.

> [!TIP]
> If a *single* message genuinely takes longer than 30 minutes (for example,
> video transcoding), raise `consumer-timeout` for that specific queue via a
> policy—or persist the job state and ack—rather than raising the node-wide
> default for every queue.
