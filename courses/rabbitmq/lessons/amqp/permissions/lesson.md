---
title: Vhosts and permissions
summary: Give an application user exactly the access it needs, and no more.
kind: task
minutes: 6
sources:
- "cmd:rabbitmqctl set_permissions"
- "target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#default_vhost"
concepts: [vhosts-permissions]
assumes: [Your first message]
workspace:
  type: vhost
  setup:
    users:
    - {name: "$VHOST.app", password: app}
    exchanges:
    - {name: orders, type: topic}
    - {name: audit, type: fanout}
    queues:
    - {name: billing}
    bindings:
    - {source: orders, destination: billing, routing_key: "order.#"}
console:
  examples:
  - rabbitmqctl list_permissions -p $VHOST
  - rabbitmqctl list_user_permissions $VHOST.app
checks:
- id: publish
  type: access
  title: "`$VHOST.app` can publish to `orders`"
  user: "$VHOST.app"
  password: app
  actions:
  - {publish: orders, routing_key: order.created, expect: ok}
  hint: Publishing needs **write** permission on the exchange.
- id: no-declare
  type: access
  title: It cannot declare queues or exchanges
  user: "$VHOST.app"
  password: app
  actions:
  - {declare_queue: sneaky, expect: denied}
  - {declare_exchange: sneaky, expect: denied}
  hint: Declaring a queue or exchange needs **configure** permission on its name. Make the configure regex match nothing.
- id: no-audit
  type: access
  title: It cannot publish to `audit`
  user: "$VHOST.app"
  password: app
  actions:
  - {publish: audit, expect: denied}
  hint: The write regex is matched against the exchange name. `^orders$` matches `orders` and nothing else.
- id: read-billing
  type: access
  title: It can read from `billing`
  user: "$VHOST.app"
  password: app
  actions:
  - {consume: billing, expect: ok}
  hint: Consuming needs **read** permission on the queue.
hints:
- "`rabbitmqctl set_permissions -p $VHOST <user> <configure> <write> <read>` takes three regular expressions."
- "An empty string matches nothing: `\"\"` for configure."
- "`rabbitmqctl set_permissions -p $VHOST $VHOST.app \"\" \"^orders$\" \"^billing$\"`"
---

A single RabbitMQ cluster often serves many applications, environments, or
tenants. To keep them from colliding—or reading each other's messages—RabbitMQ
organises resources into **vhosts** (virtual hosts).

### Vhosts: hard isolation boundaries

A **vhost** is a self-contained namespace with its own exchanges, queues,
bindings, policies, and permission table. Nothing crosses vhost boundaries:
an exchange in vhost A can never route to a queue in vhost B.

Creating a user only lets RabbitMQ verify *who* they are (authentication).
A user cannot even open a connection to a vhost until an administrator
grants them **permissions** in that vhost (authorization).

### The three permission regexes

Permissions in RabbitMQ are three **regular expressions** per user per
vhost, matched against the names of exchanges and queues whenever the user
runs an AMQP operation:

| Permission | Operations allowed | Regex matched against |
|---|---|---|
| `configure` | declare or delete queues and exchanges | the queue or exchange name |
| `write` | publish to an exchange; bind a queue *to* an exchange | the exchange name (and the queue name when binding) |
| `read` | consume or `basic.get` from a queue; bind *from* an exchange | the queue name (and the exchange name when binding) |

You grant permissions with `rabbitmqctl`:

```sh
rabbitmqctl set_permissions -p <vhost> <user> "<configure>" "<write>" "<read>"
```

Two regex rules trip up almost everyone the first time:

1. **Regexes are unanchored by default.** Writing `orders` matches `orders`,
   `orders-archive`, and `reorders`. To allow *only* an exact name, anchor
   both ends: `^orders$`.
2. **An empty string (`""`) matches nothing.** Use `""` to deny a permission
   completely. (By contrast, `".*"` matches every resource name.)

> [!IMPORTANT]
> **Least privilege in production:** Runtime applications rarely need
> `configure` permission. Let your deployment tooling or infrastructure
> scripts declare exchanges, queues, and bindings; give the application user
> `configure=""`, `write` only on the exchanges it publishes to, and `read`
> only on the queues it consumes from. If that app has a bug—or its
> credentials leak—it cannot declare a hidden queue to siphon off every event
> in the vhost.

## Try it

In your vhost (`$VHOST`), the lab has already created the topology:

- topic exchange `orders`, bound to queue `billing`,
- fanout exchange `audit`,
- user `$VHOST.app` (password `app`), currently with **no permissions at all**.

Use the console to run `rabbitmqctl set_permissions` so that `$VHOST.app`:

- **cannot** declare any queues or exchanges (`configure` matches nothing),
- **can** publish to `orders`, and **cannot** publish to `audit`,
- **can** consume from `billing`.

When you click **Check**, the lab connects as `$VHOST.app` and tests each of
those four actions against the broker.

> [!NOTE]
> `set_permissions` takes effect on new channels (existing channels cache
> permissions). In production, create dedicated credentials per application
> and never share `guest`—which RabbitMQ restricts to `localhost` by default
> unless `loopback_users` is relaxed (as this lab does).

