---
title: File descriptors
summary: Every connection and every open file costs a descriptor. Read the limits, and know what happens when they run out.
kind: quiz
minutes: 8
sources:
- "cmd:rabbitmq-diagnostics status"
- "cmd:cat /proc/<beam pid>/limits"
concepts: [file-descriptors]
assumes: [Where the memory went]
quiz:
  questions:
  - id: read
    prompt: |
      `rabbitmq-diagnostics status` on rmq1 shows:

      ```
      File Descriptors
      Total: 85, limit: 19903
      Sockets: 9, limit: 17910
      ```

      What is the most client connections this node will accept?
    options:
    - {id: sockets, label: "About 17,900: the socket limit, which RabbitMQ sets to 90% of the descriptor limit"}
    - {id: total, label: "About 19,900: every descriptor can be a connection"}
    - {id: unlimited, label: Unlimited; descriptors only matter for queue files}
    answer: sockets
    explanation: >-
      Each AMQP connection is one TCP socket, and a socket is a file
      descriptor. RabbitMQ keeps about 10% of descriptors for files
      (message store, queue indexes, logs) and allows the rest as
      sockets. Inter-node links, the management listener and CLI
      connections use sockets too.
  - id: where-from
    prompt: "The lab containers run with `ulimit -n 20000`, and `status` says `limit: 19903`. On your VMs, `status` says `limit: 927`. Where does that number come from?"
    options:
    - {id: os, label: "The OS limit for the RabbitMQ process (on systemd: `LimitNOFILE` in the unit), minus a few reserved; 1024 is the common default"}
    - {id: conf, label: "`rabbitmq.conf`, which defaults to 1024"}
    - {id: ram, label: RabbitMQ computes it from available RAM}
    answer: os
    explanation: >-
      RabbitMQ uses whatever the kernel allows the process. With systemd,
      `ulimit` in a shell doesn't apply; set `LimitNOFILE=` in a drop-in
      (`systemctl edit rabbitmq-server`) and restart the service. Check
      the running process with `cat /proc/$(pgrep -f beam.smp)/limits`.
      Production guidance is tens of thousands at least (for example 65536).
  - id: exhausted
    prompt: "At 18:00, a deploy restarts 400 app pods that each open 50 connections. The node's socket limit is 17,910 and 3,000 are in use. What happens?"
    options:
    - {id: refuse, label: "New connections fail once the limit is reached; existing connections keep working. The log shows accept errors (emfile)."}
    - {id: crash, label: The node crashes and the cluster loses it}
    - {id: alarm, label: "A resource alarm blocks all publishers, like the memory alarm"}
    answer: refuse
    explanation: >-
      400 × 50 = 20,000 new connections on top of 3,000. Accepting a
      socket needs a free descriptor; without one, the accept fails and
      the client sees a refused or reset connection. There's no
      descriptor alarm that blocks publishers. Clients that reconnect in
      a tight loop make it worse. Connection pooling (one connection per
      process, many channels) is the real fix.
  - id: channels
    prompt: "A service opens one connection and 200 channels on it. How many file descriptors does that cost on the broker?"
    options:
    - {id: one, label: "One: channels are multiplexed over the connection's single socket"}
    - {id: two-hundred, label: "200: one per channel"}
    - {id: two-oh-one, label: "201: one per channel plus the connection"}
    answer: one
    explanation: >-
      Channels are lightweight and share the TCP connection. They cost
      memory (a process each, see `connection_channels` in
      `memory_breakdown`) but not descriptors. That's why "one connection
      per process, a channel per thread" is the standard client pattern.
  - id: monitor
    prompt: Which of these should page you before clients start failing?
    options:
    - {id: ratio, label: "`rabbitmq_process_open_fds / rabbitmq_process_max_fds` (Prometheus) above ~80%, or a fast rise in connections"}
    - {id: alarms, label: "`rabbitmq-diagnostics check_alarms`"}
    - {id: ping, label: "`rabbitmq-diagnostics ping`"}
    answer: ratio
    explanation: >-
      Neither health check knows about descriptors: there's no descriptor
      alarm, and `ping` passes as long as the VM answers. Alert on the
      ratio, and on connection churn (`rabbitmq_connections_opened_total`
      rising fast), which usually comes first.
---

To the Linux kernel, almost everything RabbitMQ opens consumes a **file
descriptor (FD)**: client TCP sockets, Erlang inter-node links, the HTTP
management listener, CLI connections, message store files, queue indexes,
and logs. The kernel enforces a hard cap on how many descriptors a single
process may hold at once. Hit that cap and the broker stops accepting new
connections — even if CPU, memory, and disk are nearly idle.

### How RabbitMQ budgets its descriptors

Check a running node's descriptor budget with `rabbitmq-diagnostics status`:

```text
$ rabbitmq-diagnostics status | grep -A3 'File Descriptors'
File Descriptors
Total: 85, limit: 19903
Sockets: 9, limit: 17910
```

RabbitMQ takes whatever limit the OS grants the `beam.smp` process, subtracts
a small internal reserve (~100 FDs), and splits the rest **90% / 10%**:

```text
  OS LimitNOFILE (e.g. 20,000)
   └─► Available to RabbitMQ (~19,903)
        ├─ ~90% Sockets (17,910)  AMQP, inter-node, HTTP, CLI
        └─ ~10% Files   (~1,993)  Store, queue indexes, logs
```

### Where the limit comes from on VMs

RabbitMQ does **not** set this limit in `rabbitmq.conf` — it inherits
whatever the OS service manager assigns to the process. Fresh Linux installs
often default to **`1024`** (which shows up as `limit: 927` after the
internal reserve), far too low for a production cluster.

Under systemd, running `ulimit -n` in your shell has no effect on the
daemon. Instead, raise `LimitNOFILE` in a systemd drop-in (`systemctl edit
rabbitmq-server`) to at least `65536` and restart the service. You can
verify the live kernel limit of the running Erlang VM at any time with:

```sh
cat /proc/$(pgrep -f beam.smp)/limits | grep "Max open files"
```

### Connections vs. channels, and what happens at the limit

Each AMQP **connection** uses one TCP socket (one FD). **Channels** are
multiplexed inside that TCP connection — opening 200 channels on one
connection still costs only **1 file descriptor** (channels cost memory in
`connection_channels`, not FDs). That is why well-behaved applications open
one connection per process and share it across threads via channels.

If a deploy storm or connection leak exhausts the socket limit:

- There is **no resource alarm** and the node does **not crash**.
- Existing connections keep working normally.
- Every new `accept()` call fails with `emfile`, so new clients see refused
  or reset connections (and tight reconnect loops pile on even harder).

Because there is no descriptor alarm, neither `rabbitmq-diagnostics ping`
nor `check_alarms` will warn you. Instead, alert in Prometheus when
`rabbitmq_process_open_fds / rabbitmq_process_max_fds` exceeds **~80%**, and
watch `rabbitmq_connections_opened_total` for sudden connection churn.

## Check your understanding

Answer the five questions below to verify how descriptor limits, sockets,
channels, and monitoring fit together.

> [!NOTE]
> The lab cannot lower a container's kernel descriptor limit dynamically, so
> this lesson is a quiz rather than a hands-on fault injection. On your own
> VMs, inspect both `rabbitmq-diagnostics status` and
> `systemctl show rabbitmq-server -p LimitNOFILE`.

