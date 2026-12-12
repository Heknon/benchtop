---
title: Reading the node logs
summary: Real lines from this lab's nodes. What each one means, and which one should wake you up.
kind: quiz
minutes: 8
concepts: [logs, key-metrics]
assumes: [Mirroring with a policy, Resource alarms]
sources:
- "target/plugins/rabbit-3.13.7/ebin/rabbit_reader.beam"
- "target/plugins/rabbit-3.13.7/ebin/rabbit_mirror_queue_misc.beam"
- "target/plugins/rabbit-3.13.7/ebin/rabbit_alarm.beam"
- "target/plugins/rabbit-3.13.7/ebin/rabbit_channel.beam"
quiz:
  questions:
  - id: unexpected
    prompt: |
      This is the most common warning in this lab's logs:

      ```
      [warning] <0.81253.0> client unexpectedly closed TCP connection
      ```

      What happened?
    options:
    - {id: noclose, label: "The client went away without sending `connection.close`: the process exited, crashed, or a load balancer or firewall cut the socket"}
    - {id: broker, label: The broker closed the connection because of an error}
    - {id: heartbeat, label: The broker missed the client's heartbeats}
    answer: noclose
    explanation: "A short script that exits without closing its connection causes this. One now and then is noise. Hundreds a minute means a client is churning connections, or something on the network is cutting them."
  - id: timeout
    prompt: |
      ```
      [warning] <0.80312.0> Consumer 'ctag1.873d...' on channel 1 and queue 'reports'
      in vhost 'run-b51beef2c6' has timed out waiting for a consumer acknowledgement
      of a delivery with delivery tag = 4. Timeout used: 3000 ms.
      ```

      What does the broker do next?
    options:
    - {id: close, label: "Closes the consumer's channel with `PRECONDITION_FAILED`; its unacknowledged messages go back to the queue and are redelivered, possibly to another consumer"}
    - {id: drop, label: Drops message 4 and carries on}
    - {id: dlx, label: Dead-letters message 4}
    answer: close
    explanation: "The consumer probably finished its work anyway, so the redelivery gets processed twice. The default timeout is 30 minutes. A handler that can run longer needs a higher timeout, or should ack early and track the work itself."
  - id: stopped
    prompt: |
      Twenty of these appeared within a minute, from billing's workers:

      ```
      [error] <0.7701.0> operation basic.consume caused a channel exception not_found:
      queue 'billing' in vhost 'pipeline' process is stopped by supervisor
      ```

      What's going on?
    options:
    - {id: down, label: "The queue still exists in the metadata, but its process isn't running: its node is down or restarting and it has no mirror to take over. Consumers retry and fail until it comes back"}
    - {id: deleted, label: Someone deleted the queue}
    - {id: perm, label: "Billing lacks `read` permission on the queue"}
    answer: down
    explanation: "This is an unmirrored classic queue whose home node went away. Whatever was in it is unavailable until that node is back, and lost if the node's disk is lost. `lost-after-patch` in the incidents pack is this line, in production."
  - id: promote
    prompt: |
      After `rmq1` stopped, `rmq3` logged:

      ```
      [info] <0.4123.0> Mirrored queue 'orders.6' in vhost 'ws-b65297c2':
      Promoting mirror <rabbit@rmq3.1797014980.46581.0> to leader
      ```

      What should you check next?
    options:
    - {id: synced, label: "Whether that mirror was synchronised when it was promoted. If it wasn't, messages that only the old leader held are gone. Then check that a new mirror is added and synchronised, or the queue runs with one copy"}
    - {id: nothing, label: Nothing. Promotion means no data was lost}
    - {id: restart, label: "Restart `rmq3` so the old leader can take over again"}
    answer: synced
    explanation: "`ha-promote-on-failure` and `ha-promote-on-shutdown` decide whether an unsynchronised mirror may be promoted. Look for `Adding mirror on node ...` and `Synchronising:` lines afterwards."
  - id: watermark
    prompt: |
      Every node logs this at boot:

      ```
      [info] <0.248.0> Memory high watermark set to 9652 MiB (10121215180 bytes)
      of 16087 MiB (16868691968 bytes) total
      ```

      The VM it runs on has 2 GiB of RAM, but it shares a host with 16 GiB. What's wrong?
    options:
    - {id: host, label: "The node read the host's RAM, not its own limit, so the watermark is far above what it can actually use. It will be OOM-killed before any memory alarm blocks publishers. Set `total_memory_available_override_value`, or use an absolute watermark"}
    - {id: fine, label: Nothing. The watermark is a relative fraction and adjusts itself}
    - {id: low, label: The watermark is too low and will block publishers early}
    answer: host
    explanation: "This lab's nodes logged exactly this line before `total_memory_available_override_value = 1GB` was added to `rabbitmq.conf`. Containers and some hypervisors give exactly this result. Check the line on every node you look after."
  - id: alarm
    prompt: |
      ```
      [warning] <0.300.0> memory resource limit alarm set on node rabbit@rmq2.
      ...
      [warning] <0.300.0> memory resource limit alarm cleared across the cluster
      ```

      Between those two lines, what did publishers see?
    options:
    - {id: blocked, label: "Every publishing connection, on every node, was blocked (`connection.blocked`) and their publishes stalled. Consumers kept running"}
    - {id: rmq2, label: Only publishers connected to rmq2 were blocked}
    - {id: errors, label: Publishes failed with an error}
    answer: blocked
    explanation: "A resource alarm on any node blocks publishers across the whole cluster. This is the `publishers-hang` incident. The `connection_blocked` metric shows it from the client side."
  - id: worry
    prompt: Which of these lines should page someone at 3 a.m.?
    options:
    - {id: stopped, label: "`queue 'billing' in vhost 'pipeline' process is stopped by supervisor`"}
    - {id: closed, label: "`client unexpectedly closed TCP connection`, once"}
    - {id: sync, label: "`Mirrored queue 'email' in vhost 'pipeline': Synchronising: 0 messages to synchronise`"}
    - {id: deprecated, label: "`Deprecated features: management_metrics_collection`"}
    answer: stopped
    explanation: "A queue that can't run means consumers can't consume and publishes routed to it are lost (or nacked, with confirms). The others are routine or something to plan for. Alert on metrics where you can; the logs tell you why."
---

Metrics tell you **that** something changed; the node logs tell you **why**.
A sudden jump in redeliveries or a stalled publisher looks mysterious on a
graph until a single log line names the consumer timeout, the stopped queue,
or the memory alarm behind it.

Every log excerpt in this quiz was captured directly from this lab's own
nodes while other lessons ran (with only the timestamps stripped).

## Where logs live and how to read a line

In this lab each node logs to stdout (`docker logs rabbitmq-lab-rmq1-1`). On
a VM, logs default to `/var/log/rabbitmq/rabbit@<host>.log`. If you have CLI
access without SSH to the log files, `rabbitmq-diagnostics log_tail -N 200`
and `rabbitmq-diagnostics log_tail_stream` stream logs directly from the node.

Every line follows the same structure:

```text
2026-12-11 19:31:23+00 [error] <0.798986.0> Error on AMQP...
└─────────┬──────────┘ └──┬──┘ └────┬─────┘ └──────┬───────┘
      timestamp         level   Erlang PID      message
```

- **Level** (`debug`, `info`, `warning`, `error`): `info` is the default and
  worth keeping in production — it records node joins/leaves, mirror
  promotions, synchronisations, and boot-time resource limits.
- **Erlang PID** (`<0.798986.0>`): identifies the exact connection, channel,
  or queue process that logged the event. Grepping for one PID lets you trace
  a single connection's full story through interleaved traffic.
- **Client identity**: connection lines include source/destination addresses,
  vhost, username, and the **connection name** set by the client (such as
  `pipeline-orders`). Always set a connection name in your apps — it turns an
  anonymous IP into a service name during an incident.

## Four rules before you grep

1. **Every node logs only what it saw.** A client disconnect is logged on the
   node that accepted the TCP socket. A mirror promotion is logged on the node
   taking over as leader. Never conclude "the logs are clean" after checking
   only one node — search the entire cluster.
2. **Connection errors vs. channel errors.** A connection-level error tears
   down the whole TCP socket. A channel-level exception (such as a consumer
   acknowledgement timeout or `NOT_FOUND` on a stopped queue) closes **only
   that channel** and requeues its unacknowledged messages. Clients that don't
   handle channel-close callbacks often appear silently "stuck".
3. **Check boot-time watermarks and alarms.** At startup, each node logs its
   calculated memory high watermark alongside the total RAM it detected. In
   containers or shared hypervisors, RabbitMQ can misread host RAM instead of
   the container's limit — leaving it vulnerable to OOM-kill before an alarm
   ever fires. And remember: once a memory or disk alarm sets on **any** node,
   publishers are blocked across the **entire** cluster until it clears.
4. **Separate routine noise from 3 a.m. pages.** Occasional unexpected TCP
   closes (short-lived scripts exiting without `connection.close`), routine
   mirror syncs, and deprecation notices belong in dashboards or backlog
   tickets. A queue process stopped by its supervisor, or an unsynchronised
   mirror promotion risking data loss, needs immediate attention.

> [!TIP]
> Alert on metrics whenever possible, then jump to the node logs to diagnose
> the root cause. Use the questions below to practise reading real broker
> events.
