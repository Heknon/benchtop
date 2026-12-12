---
title: The memory alarm
summary: Push one node over its memory watermark and see who gets blocked.
kind: experiment
minutes: 10
concepts: [memory-watermark, credit-flow, connection-blocked]
assumes: [The memory watermark on a VM]
sources:
- "cmd:rabbitmqctl set_vm_memory_high_watermark"
- "metric:rabbitmq_alarms_memory_used_watermark"
tools: [victoriametrics:explore]
console:
  examples:
  - rabbitmqctl list_connections name state
  - rabbitmq-diagnostics alarms
experiment:
  hypothesis: When rmq2 hits its memory alarm, publishers connected to rmq1 keep publishing.
  steady_state:
    backend: victoriametrics
    query: sum(rate(pipeline_published_total[30s]))
    label: orders published/s
    direction: below
    threshold: 25
  baseline_s: 40
  inject:
    cluster:
      memory_watermark: {node: rmq2, value: 50MB}
  duration_s: 60
  recovery_s: 50
quiz:
  questions:
  - id: outcome
    kind: outcome
    prompt: Did the hypothesis hold?
    options:
    - {id: held, label: "Yes, publishers on rmq1 kept going"}
    - {id: rejected, label: "No, publishing stopped"}
    - {id: aborted, label: The experiment was aborted}
    explanation: The alarm on rmq2 blocked the publisher on rmq1 too.
  - id: who
    prompt: "Which connections were blocked? Run `rabbitmqctl list_connections name state` during the fault."
    options:
    - {id: publishers, label: "Every connection that publishes, on every node; consumers kept working"}
    - {id: rmq2, label: Only connections to rmq2}
    - {id: all, label: Every connection, consumers included}
    - {id: none, label: None; the alarm only logs a warning}
    answer: publishers
    explanation: "A connection shows `blocking` until it next publishes, then `blocked`. Consumers aren't blocked: draining queues is how the node gets its memory back."
  - id: client
    prompt: What does a pika `BlockingConnection` publisher see while blocked?
    options:
    - {id: hang, label: "`basic_publish` stops returning (the socket isn't read), unless the connection sets `blocked_connection_timeout`, which closes it after that long"}
    - {id: error, label: An exception on every publish}
    - {id: nack, label: A nack for every message}
    answer: hang
    explanation: The broker simply stops reading the socket. Clients can register for `connection.blocked` / `connection.unblocked` notifications and should alert on them, not just time out.
  - id: cause
    prompt: In production, what usually drives a node over its watermark?
    options:
    - {id: backlog, label: "A growing backlog of messages (especially unacked or with large bodies), many connections and channels, or a queue process that can't keep up"}
    - {id: publishers, label: Too many publishers alone}
    - {id: disk, label: A full disk}
    answer: backlog
    explanation: "`rabbitmq-diagnostics memory_breakdown` shows where the memory is. In 3.13, classic queues page most messages to disk, so connection and channel memory and binary references often dominate."
---

When a node's resident memory crosses its **high watermark**, it raises a
**memory alarm** — RabbitMQ's back-pressure of last resort. Rather than
letting queues grow until the Linux OOM killer terminates the broker,
RabbitMQ throttles incoming traffic while leaving consumers free to drain
the backlog.

### What happens to a blocked connection

When an alarm triggers, RabbitMQ does not throw AMQP errors or nack
messages. Instead, it marks publishing connections as `blocking` — and the
moment a connection sends its next publish frame, RabbitMQ:

1. Sends an AMQP `connection.blocked` notification to the client.
2. Transitions the connection's state to **`blocked`**.
3. **Stops reading from that client's TCP socket** until the alarm clears
   (at which point it sends `connection.unblocked` and resumes reading).

In a synchronous client like Python's pika `BlockingConnection`, a blocked
socket simply makes `basic_publish` hang until the alarm clears — unless the
client configured `blocked_connection_timeout`, in which case the client
closes the connection after waiting that long. Production publishers should
register a callback for `connection.blocked` / `connection.unblocked` so
they can log and alert immediately instead of silently stalling.

In production, memory alarms are most often triggered by a growing backlog
(especially unacknowledged messages or large payloads), connection/channel
leaks, or a queue process falling behind. Running
`rabbitmq-diagnostics memory_breakdown` shows exactly which subsystem is
holding the RAM.

### How this experiment simulates an alarm

Rather than pumping gigabytes of traffic into the cluster, the lab safely
triggers a real memory alarm on **`rmq2`** by lowering its watermark below
its current memory usage:

```sh
rabbitmqctl set_vm_memory_high_watermark absolute 50MB
```

(This is the same command operators use in staging to verify alerting and
client `connection.blocked` handling.)

## Run the experiment

When you press **Start experiment**, the lab will:

1. Record **40 s** of healthy baseline traffic.
2. Lower **`rmq2`**'s memory watermark to `50MB` for **60 s** so it enters a
   memory alarm.
3. Restore `rmq2`'s watermark and observe **50 s** of recovery.

The order publisher is connected to **`rmq1`**, *not* `rmq2`. Before you
start, decide whether you expect publishing on `rmq1` to continue while
`rmq2` is in alarm.

During the 60 s fault window, run these in the console (switch to `rmq2` for
`alarms`, and check `list_connections` on `rmq1`):

```sh
rabbitmq-diagnostics alarms               # inspect active alarms
rabbitmqctl list_connections name state   # watch running -> blocking -> blocked
```

