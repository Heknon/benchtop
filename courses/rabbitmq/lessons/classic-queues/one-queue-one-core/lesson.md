---
title: One queue, one core
summary: Push as hard as you can through one queue, then through four, on the same node.
kind: experiment
minutes: 10
concepts: [queue-process, sharding]
assumes: [A queue lives on one node]
tools: [victoriametrics:explore]
experiment:
  hypothesis: Four queues on the same node carry more messages per second than one queue.
  steady_state:
    backend: victoriametrics
    query: sum(rate(rabbitmq_global_messages_received_total[15s]))
    label: messages/s into the cluster
  baseline_set:
    cluster:
      perf_test:
        seconds: 55
        args: [--uri, "amqp://guest:guest@rmq1:5672", -x, "2", -y, "2", -u, perf.one, -s, "100", --auto-delete, "true"]
  baseline_s: 55
  inject:
    cluster:
      perf_test:
        seconds: 55
        args: [--uri, "amqp://guest:guest@rmq1:5672", -x, "4", -y, "4", --queue-pattern, "perf.many-%d", --queue-pattern-from, "1", --queue-pattern-to, "4", -s, "100", --auto-delete, "true"]
  duration_s: 55
  recovery_s: 20
quiz:
  questions:
  - id: ratio
    kind: ratio
    prompt: How did the rate through four queues compare with one queue?
    numerator: [70, 108]
    denominator: [15, 52]
    options:
    - {id: same, label: About the same (less than 1.3×), max: 1.3}
    - {id: more, label: "Clearly more (1.3× to 2.5×)", min: 1.3, max: 2.5}
    - {id: lots, label: "Much more (2.5× or above)", min: 2.5}
    explanation: >-
      Each queue is one Erlang process, and one process runs on one scheduler
      (one core) at a time. Four queues can only go faster if there are idle
      cores for them. In this lab three nodes and the load generator share one
      small machine, so the gain is often small or nothing; on a dedicated
      node with many cores, spreading one hot queue over several is how you
      lift its ceiling. Whichever you saw, check the node's CPU before you
      blame the queue.
    hint: Compare the plateau in the baseline with the plateau during the inject phase.
  - id: why
    prompt: Why does one queue have a ceiling at all?
    options:
    - {id: process, label: "A classic queue is a single Erlang process: every enqueue, delivery and ack for that queue goes through it, one at a time"}
    - {id: disk, label: Each queue has its own file and the disk is the bottleneck}
    - {id: network, label: One queue gets one TCP connection}
    - {id: license, label: RabbitMQ limits each queue's rate}
    answer: process
    explanation: >-
      The queue process serialises its work. Once it's busy all the time, more
      publishers or consumers on that queue only make it slower. More queues
      means more processes, spread over all the node's cores (and, with
      different home nodes, over the cluster).
  - id: real
    prompt: Your team sees one queue at a steady 12,000 msg/s and its node at 30% CPU. What does that suggest?
    options:
    - {id: ceiling, label: "The queue may be at its single-process ceiling even though the node has idle cores; sharding the work over more queues would raise the limit"}
    - {id: fine, label: "Plenty of headroom: 30% CPU"}
    - {id: bigger, label: A bigger VM would let the queue go faster}
    answer: ceiling
    explanation: Node CPU is the average over all cores. A queue pinned at one core shows as a fraction of the total. Look at the queue's own reductions, or try a second queue.
sources:
- "target/plugins/rabbit-3.13.7/ebin/rabbit_amqqueue_process.beam"
- "course/evidence/spike.out"
---

Every classic queue in RabbitMQ is backed by **one Erlang process**
(`rabbit_amqqueue_process`). On the Erlang VM (BEAM), a single process owns a
single message mailbox and runs on **one scheduler thread (one CPU core) at a
time**.

That means every operation touching a queue—every publish routed in, every
delivery pushed to a consumer, and every `basic.ack` coming back—is serialised
through that single process, one step at a time:

```text
  1 hot queue (1 process)         4 queues (4 processes)
  =======================         ======================
  Core 1: [ queue A  100% ]       Core 1: [ queue 1 ]
  Core 2: [  idle      0% ]       Core 2: [ queue 2 ]
  Core 3: [  idle      0% ]       Core 3: [ queue 3 ]
  Core 4: [  idle      0% ]       Core 4: [ queue 4 ]
```

Once a queue process is running continuously on its core, it has hit its
**single-core ceiling**:

- **Adding more publishers or consumers** to the same queue won't lift the
  ceiling—in fact, it often makes throughput worse by growing the process's
  mailbox and garbage-collection overhead.
- **Scaling the VM up with more cores** won't help a single queue either; one
  Erlang process still uses at most one core.
- **Aggregate node CPU can hide the bottleneck.** On an 8-core node, a single
  queue pinned at 100% of one core only adds 12.5% to the node's average CPU
  reading. Seeing "30% node CPU" does not guarantee a hot queue has headroom—
  check per-queue reductions or test splitting the workload across more queues.

To use multiple cores on one node (or multiple nodes across a cluster), you
need **more queues**, giving BEAM multiple independent processes to schedule in
parallel.

## Run the experiment

Press **Start experiment** to run [PerfTest](https://perftest.rabbitmq.com/)
against **`rmq1`** with 100-byte messages in two back-to-back phases:

1. **Baseline (55 s):** 2 publishers and 2 consumers pushing through **one**
   queue (`perf.one`) as fast as possible.
2. **Inject (55 s):** 4 publishers and 4 consumers spread across **four**
   queues (`perf.many-1` through `perf.many-4`) on the same node.
3. **Recovery (20 s):** PerfTest stops and the cluster returns to background
   pipeline traffic.

Watch the chart (cluster-wide publish rate in messages/s) and compare the
baseline plateau against the inject plateau. Then answer the quiz—the first
question is graded directly against the ratio your run measured.

> [!NOTE]
> Four queues only beat one queue when the host actually has spare CPU cores
> available. Because this lab runs all three RabbitMQ nodes and PerfTest on one
> shared machine, the speedup here can be modest or flat; on a dedicated
> multi-core production VM, sharding a hot queue is how you break the
> single-core ceiling. Always check host CPU before blaming a queue.

