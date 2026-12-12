---
title: The memory watermark on a VM
summary: Set the memory high watermark so the node blocks publishers before the OS kills it.
kind: config
minutes: 8
concepts: [memory-watermark, credit-flow]
assumes: [The cluster]
sandbox:
  image: rabbitmq:3.13-management
checks:
- id: boots
  type: exit
  title: The node boots with your configuration
  code: 0
  hint: Read the node's last log lines in the output. A typo in a key name stops the node at boot.
- id: limit
  type: node
  title: The memory alarm fires at 384 MiB (within 5%)
  where:
    vm_memory_high_watermark_limit: {gte: 382520524, lte: 422785843}
  hint: >-
    This VM has 768 MiB, but the node reads the host's RAM. Tell it how much
    memory it really has (`total_memory_available_override_value`) and use a
    relative watermark of 0.5.
- id: no-paging-early
  type: node
  title: The watermark is set as a fraction, not an absolute number
  where:
    vm_memory_high_watermark_setting.relative: {gte: 0.5, lte: 0.5}
  hint: >-
    An absolute watermark is easy to forget when the VM is resized. Prefer
    `vm_memory_high_watermark.relative = 0.5` with the real memory size.
hints:
- "`rabbitmq-diagnostics status` shows `vm_memory_high_watermark_limit`: the byte count at which the alarm fires."
- "`total_memory_available_override_value = 768MB` tells the node how much memory it may assume."
- "Add `vm_memory_high_watermark.relative = 0.5` and the limit becomes 384 MiB."
sources:
- "target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#vm_memory_high_watermark.relative"
- "metric:rabbitmq_resident_memory_limit_bytes"
- "deploy/rabbitmq/rabbitmq.conf"
---

When a RabbitMQ node's memory usage crosses its **high watermark**, it
raises a **memory alarm** and blocks every publishing connection across the
cluster until memory drops back below the threshold. **Consumers stay
unblocked** so they can keep draining queues, freeing memory, and clearing
the alarm automatically.

This watermark is RabbitMQ's self-defence mechanism against the Linux **OOM
killer**. If the watermark is set too high — or calculated from the wrong
RAM total — the kernel kills the `beam.smp` process before RabbitMQ ever
raises an alarm, abruptly dropping every connection and losing all
in-memory messages.

```text
  0%                40–60% (watermark)       100% (VM RAM)
  ├───────────────────────┼─────────────────────┼────────►
  │ Normal operation      │ Alarm: block        │ Kernel
  │                       │ publishers, let     │ OOM
  │                       │ consumers drain     │ killer!
```

### How RabbitMQ computes the limit

By default, RabbitMQ compares the Erlang VM's **resident set size (RSS)** —
what the OS reports the process is actually holding in RAM — against a
fraction of detected system memory:

```ini
vm_memory_high_watermark.relative = 0.6   # 3.13 default is 0.4; 4.0 raised it to 0.6
```

Prefer a **relative** fraction (`0.4`–`0.6`) over a fixed byte count
(`vm_memory_high_watermark.absolute`): if you later resize the VM, a
relative watermark scales automatically instead of silently becoming stale.

Why stop at 40–60% instead of 90%? Two reasons:

1. **Erlang GC spikes**: garbage collection copies live data and can briefly
   double a busy process's memory footprint.
2. **OS page cache**: Linux needs free RAM to cache message store files on
   disk; starving the page cache tanks disk throughput.

### The container and shared-VM trap

On a dedicated VM, RabbitMQ usually detects total RAM accurately. It gets
that number **wrong** when it runs inside a container/cgroup without a
readable memory limit, or when other heavy processes share the same VM. In
that case, RabbitMQ sees the *host's* gigabytes of RAM and calculates a
watermark that the VM or cgroup will never let it reach.

To fix this without giving up a relative watermark, tell RabbitMQ how much
RAM it actually owns using `total_memory_available_override_value`:

```ini
total_memory_available_override_value = 4GB
vm_memory_high_watermark.relative = 0.5   # alarm fires at 2 GiB
```

## Try it

The sandbox container has **768 MiB** of real memory, but RabbitMQ will
read the underlying host's RAM (many gigabytes) unless you override it.

Edit `rabbitmq.conf` so that:

1. RabbitMQ knows its real memory budget is **768 MiB** (`768MB`).
2. The memory alarm fires at **384 MiB** — half of the real memory — set as
   a **relative** watermark (`0.5`), not an absolute byte limit.

Click **Run** to boot a fresh RabbitMQ node with your config and inspect
`vm_memory_high_watermark_limit` from `rabbitmq-diagnostics status`.

> [!NOTE]
> You can also adjust the watermark live on a running node with
> `rabbitmqctl set_vm_memory_high_watermark <fraction>`, which is useful in
> an emergency, though it resets on restart unless persisted in
> `rabbitmq.conf`.

