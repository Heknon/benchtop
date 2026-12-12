---
title: Message size
summary: Compare 1 KB and 100 KB messages through the same queue.
kind: experiment
minutes: 8
concepts: [message-size]
assumes: [Benchmarking with PerfTest]
sources:
- "target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#max_message_size"
- "metric:rabbitmq_queue_messages_bytes"
tools: [victoriametrics:explore]
experiment:
  hypothesis: Larger messages cost proportionally more per message.
  steady_state:
    backend: victoriametrics
    query: sum(rate(rabbitmq_global_messages_received_total[15s]))
    label: messages/s
  baseline_set:
    cluster:
      perf_test:
        seconds: 50
        args: [--uri, "amqp://guest:guest@rmq1:5672", -x, "2", -y, "2", -u, perf.size, -s, "1000", -c, "100", --auto-delete, "true"]
  baseline_s: 50
  inject:
    cluster:
      perf_test:
        seconds: 50
        args: [--uri, "amqp://guest:guest@rmq1:5672", -x, "2", -y, "2", -u, perf.size, -s, "100000", -c, "100", --auto-delete, "true"]
  duration_s: 50
  recovery_s: 20
quiz:
  questions:
  - id: rate
    kind: ratio
    prompt: The 100 KB messages are 100 times bigger. What was their message rate as a fraction of the 1 KB rate?
    numerator: [65, 98]
    denominator: [15, 48]
    options:
    - {id: hundredth, label: "About 1/100 or less (below 0.03)", max: 0.03}
    - {id: tenth, label: "Around 1/20 (0.03 to 0.1)", min: 0.03, max: 0.1}
    - {id: fifth, label: "Between 1/10 and 1/2 (0.1 to 0.5)", min: 0.1, max: 0.5}
    - {id: same, label: "More than half (above 0.5)", min: 0.5}
    explanation: Each message has a fixed cost (routing, a queue operation, a confirm, a delivery, an ack) plus a cost per byte. Big messages amortise the fixed part, so bytes per second go up even as messages per second fall.
    hint: Compare the two plateaus.
  - id: store
    prompt: Where does a 100 KB persistent message's body go on a 3.13 node?
    options:
    - {id: store, label: "Into the node's shared message store; the queue's index keeps a small reference (bodies under `queue_index_embed_msgs_below`, 4 KB by default, stay in the index)"}
    - {id: index, label: Into the queue's index like every message}
    - {id: memory, label: It stays in memory until consumed}
    answer: store
    explanation: Large bodies are written once to the message store and shared by every queue the message was routed to. That's why fanout of big messages is cheaper than it looks, and why one queue's backlog of big messages fills the node's disk, not just its own files.
  - id: limit
    prompt: A team wants to send 50 MB files through RabbitMQ. What should you tell them?
    options:
    - {id: claim, label: "Store the file elsewhere (object storage) and send a message with its location; 3.13 caps messages at 128 MB (`max_message_size`) and big bodies hurt memory, latency and mirroring for everyone"}
    - {id: fine, label: "Fine, as long as it's under the 128 MB limit"}
    - {id: compress, label: Compress them and it's fine}
    answer: claim
    explanation: This is the claim-check pattern. A 50 MB message ties up the connection, the channel and every mirror while it moves, delaying every message behind it.
---

Throughput benchmarks usually report messages per second, which hides a
basic physical question: **how much does payload size actually cost?**

## Fixed cost vs. per-byte cost

Every message moving through RabbitMQ pays two distinct costs:

```text
cost per message = fixed cost + (bytes × per-byte cost)
```

- **Fixed cost:** AMQP framing, exchange routing, Erlang process
  scheduling, queue index updates, confirm tracking, delivery, and
  acknowledgement. A 100-byte message and a 100 KB message pay roughly
  the same fixed work.
- **Per-byte cost:** TCP socket I/O, Erlang binary heap allocation and
  garbage collection, and writing payload bytes to disk or across
  mirrors.

When messages grow larger, those two terms trade off against each other:
the message rate falls, while each message amortizes the fixed overhead
over more bytes.

## Where large bodies live on disk (RabbitMQ 3.13)

RabbitMQ 3.13 does not store small and large persistent bodies in the same
place:

```text
Body < 4 KB (queue_index_embed_msgs_below):
  [queue index] ── embeds body directly inside index file

Body >= 4 KB (e.g. 100 KB):
  [queue index] ── small ref ──▶ [node shared message store]
```

Bodies below `queue_index_embed_msgs_below` (4 KB by default) stay
embedded in the queue's own index. Larger bodies are written **once** to
the node's shared message store, and each queue's index stores only a
small reference. That design makes fanout of large messages cheaper than
you might expect (one write on disk, shared by every routed queue on that
node), though a backlog of large messages in one queue still consumes the
node's shared disk space.

## Why giant messages don't belong in a broker

RabbitMQ 3.13 caps individual messages at **128 MB** (`max_message_size`),
but treating that limit as a green light for multi-megabyte files is a
production anti-pattern. A 50 MB message ties up the TCP connection,
channel, Erlang binary heap, and inter-node replication links while it
moves—causing head-of-line blocking for every small message behind it.

For large payloads (files, media, bulk exports), use the **claim-check
pattern**: write the blob to object storage (such as S3 or GCS) and
publish a small RabbitMQ message containing its location and metadata.

## Run the experiment

Before pressing **Start experiment**, make a prediction: if message bodies
grow **100×** larger (from 1 KB to 100 KB), will the message rate drop by
100×, or by much less?

The lab runs 2 producers and 2 consumers through one queue with publisher
confirms (`-c 100`) in two back-to-back phases:

1. **Baseline (50 s):** 1 KB messages.
2. **Inject (50 s):** 100 KB messages.
3. **Recovery (20 s):** cool-down.

Compare the two plateaus on the chart once the run completes.

> [!TIP]
> In Explore, `sum(rate(rabbitmq_global_messages_received_total[15s]))`
> tracks messages per second. To see raw byte throughput during the two
> phases, open the Management UI's **Overview** tab and watch the
> connection data rates.
