---
title: Where the memory went
summary: A node is in a memory alarm with almost no messages. Find what's using the memory and fix the cause.
kind: task
minutes: 12
sources:
- "cmd:rabbitmq-diagnostics memory_breakdown"
- "target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#vm_memory_calculation_strategy"
concepts: [memory-breakdown, management-stats, memory-watermark]
assumes: [The memory watermark on a VM]
workspace:
  type: sandbox
  sandbox:
    nodes: 1
    config: |
      vm_memory_high_watermark.absolute = 380MB
    after_boot:
    - "sbx1 rabbitmqctl eval \"[rabbit_amqqueue:declare(rabbit_misc:r(<<\\\"/\\\">>, queue, list_to_binary(\\\"reply.\\\" ++ integer_to_list(N))), true, false, [], none, <<\\\"guest\\\">>) || N <- lists:seq(1, 5000)], ok.\""
console:
  nodes: [sbx1]
  timeout: 90
  examples:
  - rabbitmq-diagnostics memory_breakdown --unit MB
  - rabbitmq-diagnostics status
  - rabbitmqctl list_queues name messages consumers
checks:
- id: looked
  type: console
  title: You read the memory breakdown before changing anything
  regex: "memory_breakdown"
  before: set_policy|delete_queue|eval
  hint: "`rabbitmq-diagnostics memory_breakdown --unit MB` lists what the memory is used for, biggest first."
- id: cleared
  type: node
  title: The memory alarm has cleared
  where: {alarms: []}
  hint: >-
    Thousands of idle queues each cost a process, index state and
    management stats. A policy with `expires` deletes queues that have been
    unused for that long: `rabbitmqctl set_policy --apply-to queues
    expire-replies '^reply\.' '{"expires":1000}'`. Memory drops within
    half a minute.
hints:
- "Start with `rabbitmq-diagnostics memory_breakdown --unit MB`. `queue_procs` at the top with almost no messages means many queues, not big ones."
- "`rabbitmqctl list_queues name messages consumers` shows 5000 empty `reply.*` queues: an RPC client that declared a durable reply queue per request and never deleted them."
- "`rabbitmqctl set_policy --apply-to queues expire-replies '^reply\\.' '{\"expires\":1000}'`, then wait ~30 s and check `rabbitmqctl cluster_status` for alarms."
---

**#infra, 16:20**: *"`sbx1` is in a memory alarm and blocking every
publisher. The queues are basically empty. Is it a RabbitMQ memory leak?"*

When a memory alarm fires, resist the urge to blindly raise the watermark or
restart the node. The first step is always to ask **what** is holding the
RAM using `rabbitmq-diagnostics memory_breakdown --unit MB`, which ranks
every internal memory category from largest to smallest:

| Category | What it represents | Common root cause when large |
|---|---|---|
| `queue_procs`, `queue_slave_procs` | Classic queue Erlang processes (leaders & mirrors) | Thousands of queues, or large unpaged backlogs |
| `connection_readers`, `connection_writers`, `connection_channels`, `connection_other` | Per-connection and per-channel processes & buffers | Connection/channel leaks or heavy churn |
| `binary` | Shared binary heap (message bodies, frames) | Large messages or many messages in flight |
| `mgmt_db`, `metrics` | Management statistics & Prometheus metric tables | Huge number of queues, exchanges, or connections |
| `plugins` | Enabled plugins (management HTTP API, etc.) | Heavy management API scraping |
| `code`, `atom`, `other_system` | Erlang VM bytecode, atoms, runtime overhead | Roughly constant (~100 MB baseline) |
| `reserved_unallocated` | RAM held by OS for `beam.smp` that Erlang has freed internally | Recent memory spike not yet returned to the OS |

### RSS vs. Erlang's internal allocator

By default (`vm_memory_calculation_strategy = rss`), RabbitMQ compares the
process's **Resident Set Size (RSS)** — what the Linux kernel reports —
against the watermark. That is why `reserved_unallocated` appears in the
breakdown: Erlang's memory allocators keep freed slabs around for reuse, so
RSS can stay elevated briefly even after objects are deleted, until the
allocators release pages back to the OS.

### Why "empty" queues can still trigger an alarm

Every declared queue — even with **zero messages** — has a live Erlang
process (`queue_procs`), disk index metadata, and statistics entries in
`mgmt_db` and `metrics`. A classic production bug is an RPC client that
declares a durable `reply.*` queue for every request and forgets to delete
it (or set `auto_delete` / `x-expires`). Five thousand empty queues can
quietly consume hundreds of megabytes and trip the memory alarm.

When you need to clean up thousands of leaked queues matching a naming
pattern, deleting them one by one is painfully slow. Instead, apply a
**policy** with `expires` (in milliseconds) — RabbitMQ automatically deletes
any matching queue that has had no consumers and no activity for that
duration:

```sh
rabbitmqctl set_policy --apply-to queues expire-replies '^reply\.' '{"expires":1000}'
```

## Try it

`sbx1` has a `380MB` memory watermark and is currently in a memory alarm.

1. Run `rabbitmq-diagnostics memory_breakdown --unit MB` **first** (before
   making any changes) to see which category dominates.
2. Inspect the queues (`rabbitmqctl list_queues name messages consumers`) to
   confirm what is driving that memory usage.
3. Fix the **root cause** so the alarm clears automatically — do **not**
   raise the watermark. Give the node ~30 seconds after cleanup for RSS to
   drop and the alarm to clear.

> [!TIP]
> On a node with thousands of queues, the management UI can time out while
> gathering stats for every queue. `rabbitmqctl list_queues --formatter json`
> with just two or three columns is dramatically faster.

