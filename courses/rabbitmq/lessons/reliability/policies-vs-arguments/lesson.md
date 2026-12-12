---
title: Policies instead of arguments
summary: Move dead-lettering and length limits from queue arguments into a policy you can change later.
kind: task
minutes: 8
sources:
- "cmd:rabbitmqctl set_policy"
- "api:/api/policies/{vhost}"
concepts: [policies]
assumes: [Dead-letter exchanges]
workspace:
  type: vhost
  setup:
    exchanges:
    - {name: orders.dlx, type: fanout}
    queues:
    - {name: orders.billing}
    - {name: orders.shipping}
    - {name: orders.legacy, arguments: {x-max-length: 100}}
    - {name: audit}
    policies:
    - {name: old-limits, pattern: "^orders\\.", priority: 5, definition: {max-length: 1000}}
console:
  examples:
  - rabbitmqctl list_policies -p $VHOST
  - rabbitmqctl list_queues -p $VHOST name policy arguments
  - "rabbitmqctl set_policy -p $VHOST --priority 10 --apply-to queues NAME PATTERN '{\"key\": value}'"
checks:
- id: policy
  type: policy
  title: "A policy `orders-limits` sets the DLX, a length limit and `reject-publish` on every `orders.*` queue"
  where:
    name: orders-limits
    apply_to: queues
    definition: {dead-letter-exchange: orders.dlx, overflow: reject-publish, max-length: {gte: 1}}
  applies_to: [orders.billing, orders.shipping, orders.legacy]
  not_applies_to: [audit]
  hint: >-
    Policy keys have no `x-` prefix: `dead-letter-exchange`, `max-length`,
    `overflow`. Anchor the pattern (`^orders\.`) so `audit` isn't caught.
- id: effective
  type: queue
  title: "`orders.billing` really dead-letters to `orders.dlx`"
  where: {name: orders.billing, effective: {dead-letter-exchange: orders.dlx, overflow: reject-publish}}
  hint: "`effective_policy_definition` shows what applies. If it's still the old policy, yours has a lower priority."
- id: legacy-args
  type: queue
  title: "`orders.legacy` no longer carries its own `x-max-length` argument"
  where: {name: orders.legacy, durable: true, arguments_absent: [x-max-length]}
  hint: >-
    A queue argument wins over a policy for the same setting, and arguments
    can't be changed on an existing queue. Delete the queue and declare it
    again without arguments (`rabbitmqctl delete_queue -p $VHOST orders.legacy`,
    then `rabbitmqadmin -V $VHOST declare queue name=orders.legacy durable=true`).
hints:
- "Only one policy applies to a queue: of those whose pattern matches, the one with the highest priority. `old-limits` has priority 5."
- "`rabbitmqctl set_policy -p $VHOST --priority 10 --apply-to queues orders-limits \"^orders\\.\" '{\"dead-letter-exchange\":\"orders.dlx\",\"max-length\":50000,\"overflow\":\"reject-publish\"}'`"
- "Then fix `orders.legacy`: `rabbitmqctl delete_queue -p $VHOST orders.legacy` and `rabbitmqadmin -V $VHOST declare queue name=orders.legacy durable=true`."
---

Hardcoding `x-dead-letter-exchange`, `x-max-length`, or `x-message-ttl` in
queue arguments works fine on day one, then hurts on day two. Queue arguments
are **immutable** once the queue exists. If you later need to raise a length
limit during a traffic spike or point a queue at a new dead-letter exchange,
you have to delete and recreate the queue—and update every single publisher
and consumer that declares it. Any client still declaring the old arguments
crashes immediately with `PRECONDITION_FAILED - inequivalent arg`.

A **policy** moves those operational settings out of application code and onto
the broker. A policy matches queues (or exchanges) by a regular expression on
their name and applies a JSON map of settings dynamically. You can add,
update, or remove a policy at any time without deleting queues or redeploying
clients:

```bash
rabbitmqctl set_policy -p prod --priority 10 --apply-to queues \
  orders-limits "^orders\." \
  '{"dead-letter-exchange":"orders.dlx","max-length":50000}'
```

Notice that policy keys drop the `x-` prefix: `dead-letter-exchange`,
`max-length`, `message-ttl`, `overflow`, `expires` (and on 3.x, `ha-mode`).

## Precedence rules that trip people up

Policies are simple to set, but two precedence rules regularly surprise teams
in production:

```text
Matching policies: [old-limits (p=5)] [orders-limits (p=10)]
                                              │
                                     highest priority wins
                                              ▼
Queue args (immutable) ──override──▶ Effective settings
```

- **Exactly one policy applies to a queue.** Policies do *not* merge. If two
  policies match a queue's name, the one with the higher `priority` wins
  completely and every key from the lower-priority policy is ignored.
- **Queue arguments beat policies** for the same setting. If a queue was
  declared with `x-max-length: 100`, that argument stays in effect even when a
  policy sets `max-length: 50000`—and confusingly, the management UI still
  lists the policy as applied to the queue. The only way to clear a queue
  argument is to delete and redeclare the queue without it.
- **Operator policies** are a separate layer reserved for cluster
  administrators to enforce safety ceilings (`max-length`, `message-ttl`,
  `expires`). When both a user policy and an operator policy set a limit, the
  stricter (smaller) value wins.

> [!WARNING]
> Because policies do not merge, adding a new higher-priority policy for a
> queue must include *all* the keys you want on that queue—not just the one
> key you are changing.

## Try it

Your vhost contains three `orders.*` queues (`orders.billing`,
`orders.shipping`, `orders.legacy`) and an unrelated `audit` queue. An older
policy `old-limits` (priority 5) currently sets only `max-length: 1000`, and
`orders.legacy` was declared long ago with its own `x-max-length: 100`
argument.

1. Inspect the current state with `rabbitmqctl list_policies -p $VHOST` and
   `rabbitmqctl list_queues -p $VHOST name policy arguments`.
2. Create a policy named `orders-limits` (applied to `queues`) matching only
   `orders.*` queues—not `audit`—with a priority higher than 5. Configure it
   with `dead-letter-exchange: "orders.dlx"`, `overflow: "reject-publish"`,
   and a `max-length` of at least 1.
3. Remove `orders.legacy`'s hardcoded `x-max-length` argument by deleting the
   queue and redeclaring it as a durable queue with no arguments so the policy
   takes over.

**Check** inspects the policy, each queue's effective policy definition, and
`orders.legacy`'s arguments.

> [!TIP]
> In production, agree on a team-wide priority convention (for example: `0`
> for cluster defaults, `10` for per-application policies, `100` for temporary
> incident overrides) and keep policies under version control in a definitions
> file.
