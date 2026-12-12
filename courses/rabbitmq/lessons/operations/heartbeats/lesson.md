---
title: Heartbeats and slow consumers
summary: A handler that blocks for longer than the heartbeat timeout gets its connection killed. Keep the I/O thread free.
kind: code
minutes: 12
sources:
- "target/plugins/rabbit_common-3.13.7/ebin/rabbit_heartbeat.beam"
- "doc:pika 1.5.1 BlockingConnection.add_callback_threadsafe"
concepts: [heartbeats]
assumes: [Manual acks survive a crash]
runtime: {timeout: 120}
broker:
  setup:
    queues:
    - {name: renders, arguments: {x-consumer-timeout: 60000}}
    publish:
    - {routing_key: renders, count: 5, json: {id: "job-{n}"}, properties: {message_id: "job-{n}"}}
checks:
- id: all
  type: ledger
  title: All 5 jobs were rendered, each exactly once
  applied: {count: 5, each_once: true}
  hint: >-
    When the broker drops the connection, the job that was being rendered
    is unacked, so it goes back to the queue and gets rendered again by the
    next connection (or never, if the program dies).
- id: one-connection
  type: events
  title: One connection, with a heartbeat of 5 s or less, for the whole run
  event: connection.created
  where: {timeout: {gte: 1, lte: 5}}
  count: {min: 1, max: 1}
  noun: connections with a short heartbeat
  hint: >-
    Keep `params.heartbeat = 3`. Turning heartbeats off (0) or raising them
    hides the problem: a dead consumer would hold its messages for minutes.
    Reconnecting after every drop also fails this: fix why it drops.
- id: exit
  type: exit
  title: The program finished cleanly
  code: 0
- id: empty
  type: messages
  title: "`renders` is empty at the end"
  queue: renders
  count: {max: 0}
hints:
- "Run the starter and watch it: the first job takes 8 s, and the ack fails with `StreamLostError`. The broker log says `missed heartbeats from client, timeout: 3s`."
- "pika's `BlockingConnection` only sends heartbeats while it runs its I/O loop (`start_consuming`, `process_data_events`). A callback that sleeps for 8 s blocks that loop."
- "Start a `threading.Thread` for `render`. The channel isn't thread-safe, so the worker can't ack itself: it calls `connection.add_callback_threadsafe(functools.partial(ack, tag))`, and the main thread keeps calling `connection.process_data_events(time_limit=1)`."
---

When a consumer VM freezes or loses its network silently, TCP does not tell
RabbitMQ right away — Linux's default TCP keepalive can take **hours** to
notice a dead socket. During all that time, any unacknowledged messages
prefetched by that ghost consumer stay stuck, invisible to healthy workers.

AMQP **heartbeats** solve this at the protocol layer. Client and broker
negotiate a heartbeat timeout (for example, `3` seconds) and exchange tiny
heartbeat frames whenever the connection is otherwise idle. If RabbitMQ
hears *nothing* from a client for roughly **two heartbeat intervals**, it
declares the peer dead, closes the socket, and requeues every unacked
message for another consumer.

### Why a healthy consumer gets killed

The catch is that **your client code has to run the I/O loop** to send those
heartbeat frames. In Python's `pika.BlockingConnection`, message callbacks
run on the exact same thread as socket I/O. If your callback blocks for 8
seconds while the heartbeat timeout is 3 seconds, no heartbeats go out and
RabbitMQ kills a perfectly healthy worker:

```text
  [error] closing AMQP connection (10.0.0.7:51234 -> 10.0.0.2:5672):
  [error] missed heartbeats from client, timeout: 3s
```

When `basic_ack` finally runs, it fails with `StreamLostError`, the message
is redelivered to another consumer, and the work runs **twice**.

```text
  Broken (single thread):
  Main:   [recv]──[render 8s: NO I/O!]──► X broker drops conn

  Fixed (worker thread + I/O loop):
  Main:   [recv]──[process_data_events: beats]──[ack]──►
             │                                    ▲
  Worker:    └──────[render 8s]──add_callback_threadsafe()
```

### Choosing the right fix

| Approach | Outcome |
|---|---|
| Disable (`heartbeat=0`) or raise timeout to minutes | Hides the bug. A genuinely dead consumer now holds prefetched messages hostage for minutes or hours. |
| Offload slow work to a worker thread, keep I/O loop running | Heartbeats flow on time; dead peers are still detected within seconds. |
| Use an async client (`asyncio`, Java, .NET) | Library runs I/O separately, though you still must not block its event loop. |

There is one crucial rule when offloading work in pika: **channels are not
thread-safe**. The worker thread must *not* call `channel.basic_ack()`
directly. Instead, it schedules the ack back onto the connection's thread
with `connection.add_callback_threadsafe(functools.partial(ack, tag))`,
while the main thread stays in a `connection.process_data_events(time_limit=1)`
loop so heartbeats and scheduled callbacks are processed continuously.

## Your task

The `renders` queue holds **5 jobs**, each taking **8 seconds** in `render()`.
The starter code connects with `params.heartbeat = 3` and loses its
connection during the very first job.

Modify `starter.py` so that:

1. You **keep** `params.heartbeat = 3` (must stay ≤ 5 s) and do not modify
   `render()`.
2. Each job runs on a background `threading.Thread` while the main thread
   keeps servicing heartbeats via `connection.process_data_events(time_limit=1)`.
3. The ack runs on the main thread via `connection.add_callback_threadsafe(...)`.
4. All 5 jobs are rendered **exactly once**, on **one connection**, and the
   program exits cleanly when `renders` is empty.

