---
title: What's different in 4.x
summary: Classic mirroring is gone. See what breaks, and rebuild a poison-message setup with quorum queues on a 4.1 node.
kind: task
minutes: 15
sources:
- "cmd:rabbitmqctl set_policy"
- "cmd:rabbitmqadmin --version"
- "cmd:rabbitmqctl list_queues name type messages"
concepts: [v4-changes, quorum-queues, dead-lettering]
assumes: [A rolling upgrade, 3.12 to 3.13]
workspace:
  type: sandbox
  sandbox:
    nodes: 1
    image: rabbitmq:4.1-management
console:
  nodes: [sbx1]
  timeout: 60
  examples:
  - "rabbitmqctl set_policy ha-all '.*' '{\"ha-mode\":\"all\"}'"
  - rabbitmqadmin --non-interactive declare queue --name orders --type quorum
  - rabbitmqadmin --non-interactive declare exchange --name dlx --type fanout
  - "rabbitmqadmin --non-interactive declare binding --source dlx --destination-type queue --destination orders.dead --routing-key ''"
  - rabbitmqadmin --non-interactive publish message -k orders -m poison
  - rabbitmqadmin --non-interactive get messages -q orders -a reject_requeue_true
  - rabbitmqctl list_queues name type messages
checks:
- id: ha-refused
  type: console
  title: You saw 4.x refuse a mirroring policy
  regex: "set_policy .*ha-mode"
  succeeded: false
  output_regex: "not recognised policy settings"
  hint: "Try the policy your 3.13 cluster uses: `rabbitmqctl set_policy ha-all '.*' '{\"ha-mode\":\"all\"}'`."
- id: dlx-policy
  type: console
  title: A policy sets a delivery limit and a dead-letter exchange on `orders`
  regex: "set_policy .*delivery-limit.*dead-letter-exchange|set_policy .*dead-letter-exchange.*delivery-limit"
  hint: "`rabbitmqctl set_policy --apply-to quorum_queues orders-dlx '^orders$' '{\"delivery-limit\":3,\"dead-letter-exchange\":\"dlx\"}'`."
- id: dead-lettered
  type: console
  title: The poison message ended up in `orders.dead`, and `orders` is a quorum queue with nothing left in it
  regex: "list_queues"
  output_regex: "(?ms)(^orders\\s+quorum\\s+0\\s*$.*^orders\\.dead\\s+\\w+\\s+1\\s*$)|(^orders\\.dead\\s+\\w+\\s+1\\s*$.*^orders\\s+quorum\\s+0\\s*$)"
  hint: >-
    Reject-and-requeue the message until it passes the delivery limit
    (`rabbitmqadmin --non-interactive get messages -q orders -a
    reject_requeue_true`, a few times), then `rabbitmqctl list_queues name
    type messages`.
hints:
- "Start with the mirroring policy you know, and read the error."
- "Quorum queue: `rabbitmqadmin --non-interactive declare queue --name orders --type quorum`. Then a fanout exchange `dlx` and a queue `orders.dead` bound to it. rabbitmqadmin 2.x takes `--name`-style flags; `rabbitmqadmin help declare` lists them."
- "Policy: `--apply-to quorum_queues`, definition `{\"delivery-limit\":3,\"dead-letter-exchange\":\"dlx\"}`. Publish with `publish message -k orders -m poison` and reject it with `get messages -q orders -a reject_requeue_true` until `orders` is empty."
---

RabbitMQ 4.0 marks a clean break from the 3.x era: **classic queue mirroring
(`ha-*`) is completely removed**. Classic queues still exist, but strictly
as non-replicated, single-node queues. For high availability and data safety
on 4.x, every replicated queue must be a **quorum queue** (Raft-backed) or a
**stream**.

### What changes between 3.13 and 4.x

| Area | RabbitMQ 3.13 | RabbitMQ 4.x |
|---|---|---|
| `ha-*` policy keys | Mirror classic queues | Rejected (`not recognised policy settings`) |
| Definitions containing `ha-*` | Import succeeds | Entire import fails |
| Quorum queue `delivery-limit` | Unlimited by default | **Default of `20`**; past it, messages are dead-lettered or dropped |
| Metadata store | Mnesia | Mnesia by default; **Khepri** (Raft) available via feature flag |
| `rabbitmqadmin` | Python script (`name=value`) | Standalone 2.x CLI (`--name value` flags) |
| AMQP 1.0 | Optional plugin | Built into the core broker |

The supported upgrade path is **latest 3.13.x → 4.0 or 4.1** (rolling), with
all 3.13 feature flags enabled first. If you upgrade a cluster that still
has `ha-*` policies, those policies silently stop replicating your queues!
Before upgrading, run this pre-check on 3.13:

```sh
rabbitmq-diagnostics check_if_cluster_has_classic_queue_mirroring_policy
```

### Poison messages and `delivery-limit`

A "poison message" (malformed JSON, a bug-triggering payload) can crash a
consumer on every attempt. If the consumer rejects and requeues it, a
classic queue loops forever. Quorum queues track every redelivery in the
`x-delivery-count` header; once a message exceeds **`delivery-limit`**,
RabbitMQ stops requeuing it and routes it to the configured
`dead-letter-exchange` (or drops it if no DLX is set):

```text
  [orders (quorum)] ──► consumer rejects (requeue=true)
          ▲                     │
          └── count <= limit ───┘  (x-delivery-count++)
                                │
                          count > limit
                                ▼
                   [dlx (fanout)] ──► [orders.dead]
```

## Try it

Your sandbox is a single **RabbitMQ 4.1** node (`sbx1`). Note that 4.1 ships
with `rabbitmqadmin` 2.x, which uses `--flag value` syntax (pass
`--non-interactive` in scripts).

1. **See `ha-*` fail**: try setting a classic mirroring policy
   (`rabbitmqctl set_policy ha-all '.*' '{"ha-mode":"all"}'`) and read the
   error.
2. **Build the quorum + DLX topology**: declare a quorum queue `orders`, a
   fanout exchange `dlx`, and a queue `orders.dead` bound to `dlx`.
3. **Apply the poison-message policy**: set a policy on `quorum_queues`
   matching `^orders$` with `delivery-limit: 3` and
   `dead-letter-exchange: "dlx"`.
4. **Trigger dead-lettering**: publish one message to `orders`, then
   repeatedly fetch and reject-with-requeue it
   (`rabbitmqadmin --non-interactive get messages -q orders -a reject_requeue_true`)
   until `orders` is empty. Confirm with
   `rabbitmqctl list_queues name type messages` that `orders` has `0`
   messages and `orders.dead` holds `1`.

