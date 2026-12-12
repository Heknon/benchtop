---
title: Reconnecting after failure
summary: Connections drop. Write a consumer that reconnects, redeclares and carries on by itself.
kind: code
minutes: 12
sources:
- "api:/api/connections/{name}"
- "target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#heartbeat"
concepts: [client-recovery, heartbeats]
assumes: [Manual acks survive a crash]
runtime: {timeout: 45}
ledger: {latency_ms: 100}
broker:
  settle_s: 3
  setup:
    queues:
    - {name: tasks}
  during:
  - at_s: 1
    action: publish
    routing_key: tasks
    count: 40
    json: {id: "a-{n}"}
    properties: {content_type: application/json, message_id: "a-{n}"}
    say: published 40 tasks
  - {at_s: 3, action: close_connections, say: "dropped every connection in your vhost (a node restart, a load balancer, a network blip)"}
  - {at_s: 6, action: close_connections, say: "dropped every connection again"}
  - at_s: 8
    action: publish
    routing_key: tasks
    count: 20
    json: {id: "b-{n}"}
    properties: {content_type: application/json, message_id: "b-{n}"}
    say: published 20 more tasks
  - {at_s: 10, action: close_connections, say: "dropped every connection again"}
checks:
- id: reconnected
  type: events
  title: The consumer came back after the drops
  event: consumer.created
  where: {queue: tasks}
  count: {min: 2}
  noun: consumers registered on `tasks`
  hint: "Catch `pika.exceptions.AMQPConnectionError` and `AMQPChannelError` around the whole connect-and-consume block, wait a moment, and start again."
- id: all
  type: ledger
  title: All 60 tasks were processed
  applied: {count: 60}
  hint: The 20 tasks published at 8 s only reach a consumer that is still running and connected by then.
- id: drained
  type: queue
  title: "`tasks` is empty at the end"
  where: {name: tasks, messages: 0}
- id: exit
  type: exit
  title: The program stopped by itself, cleanly
hints:
- "Put connect, declare, `basic_qos` and consume inside one function, and call it in a `while True:` loop with `try`/`except`."
- "Give pika every node: `pika.BlockingConnection([pika.ConnectionParameters(host, port, vhost, creds) for host, port in nodes])` tries them in order."
- "Stop when you've been connected and idle for a few seconds, not when the connection drops."
---

Long-lived connections to RabbitMQ do not stay up forever. A broker node
restarts for patching, a cloud load balancer drops an idle TCP socket, a VM
migrates, or a brief network partition outlasts the heartbeat interval. Some
client libraries (such as Java's `amqp-client`) automatically reconnect in the
background; **Pika does not**. The instant a connection closes, the next call
raises `AMQPConnectionError` or `AMQPChannelError` and your consumer exits.
Any unacked messages safely return to the queue, but nothing processes them
until an external supervisor restarts the process.

## Four pieces of a self-healing consumer

To survive connection drops without losing work or exiting prematurely, build
recovery directly into your consumer:

```text
┌────────────── AMQPError + backoff ──────────────┐
▼                                                 │
Connect (AMQP_NODES) ─▶ Declare & QoS ─▶ Consume ─┘
                                           │
                                idle while connected
                                           ▼
                                      Exit cleanly
```

1. **Wrap the full lifecycle in a reconnect loop.** Put connecting, declaring,
   setting QoS, and consuming inside one function. Call it in a `while True`
   loop that catches `pika.exceptions.AMQPConnectionError` and
   `pika.exceptions.AMQPChannelError`, backs off briefly (e.g. 0.5 s), and
   reconnects. Exit the loop only when the queue has been idle *while
   connected*—not when a disconnect interrupts it.
2. **Give Pika every cluster node.** Pass a list of `pika.ConnectionParameters`
   objects to `pika.BlockingConnection(nodes)` rather than a single URL. If
   one node is down or restarting, Pika cycles through the list until it finds
   a healthy broker.
3. **Redeclare topology and channel settings on every reconnect.** Channels
   are ephemeral: `basic_qos`, consumer subscriptions, and any exclusive or
   auto-delete queues vanish when the connection dies. Redeclaring durable
   queues is idempotent, so run it fresh on every connection.
4. **Use heartbeats to detect dead peers quickly.** Without heartbeats, a
   silently severed TCP socket can hang for minutes waiting on OS timeouts.
   AMQP heartbeats close a dead connection after two missed intervals (the
   server default is 60 s; you can request a shorter value such as
   `heartbeat=10` in `ConnectionParameters`).

> [!NOTE]
> Whenever a connection drops, every unacked message that was in flight is
> redelivered to the reconnected consumer. In production, connection recovery
> and idempotent processing always go together.

## Try it

The lab publishes 40 tasks to `tasks` right away and 20 more at 8 seconds,
while forcibly closing every connection in your vhost at 3, 6, and 10 seconds.
The starter connects once using `AMQP_URL` and crashes on the first drop.

Refactor the starter into a recovering consumer:

1. Build a list of `pika.ConnectionParameters` from the comma-separated
   `host:port` entries in `AMQP_NODES` (using `AMQP_USER`, `AMQP_PASSWORD`,
   and `RUN_VHOST`, plus a short `heartbeat`).
2. Inside a reconnect loop, connect, redeclare `tasks`, set `basic_qos`, and
   consume until `tasks` has been quiet for 6 seconds while connected.
3. Catch `AMQPConnectionError` and `AMQPChannelError`, pause briefly, and
   reconnect. **Run** verifies that your consumer reconnected, processed all
   60 tasks, drained `tasks`, and exited cleanly.
