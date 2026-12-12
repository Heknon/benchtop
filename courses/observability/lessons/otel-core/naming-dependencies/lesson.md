---
title: Naming dependencies
summary: Tell the map which service sits behind a host, so two regions of one API show up as one dependency.
kind: code
minutes: 6
concepts: [peer.service, server.address, service map, dependencies]
assumes: [Semantic conventions]
sources:
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/span.py#set_attribute"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/__init__.py#SpanKind"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/__init__.py#get_tracer"
  - "target/opentelemetry-python/opentelemetry-api/src/opentelemetry/trace/__init__.py#start_as_current_span"
runtime:
  service: price-fetcher
checks:
  - id: price-api
    type: map
    title: "The map shows one `price-api` dependency, called twice"
    edge: {from: price-fetcher, to: price-api, external: true, calls: 2}
  - id: fx-rates
    type: map
    title: "`fx.example` is named `fx-rates`"
    edge: {from: price-fetcher, to: fx-rates, external: true, calls: 1}
  - id: hosts-gone
    type: map
    title: No bare hostnames left on the map
    nodes_absent: [eu.prices.example, us.prices.example, fx.example]
  - id: hosts-kept
    type: span
    title: "Each call still records its real host in `server.address`"
    where: {kind: client, attributes: {server.address: "~^(eu|us)\\.prices\\.example$|^fx\\.example$"}}
    count: {min: 3}
hints:
  - "Run `starter.py` and open the **Map** tab: you'll see three dashed boxes—one per hostname—instead of one per logical service."
  - "Add a `peer: str` parameter to `http_get` and call `span.set_attribute(\"peer.service\", peer)` while keeping `server.address` intact."
  - "Pass `\"price-api\"` for both `eu.prices.example` and `us.prices.example`, and `\"fx-rates\"` for `fx.example`."
---

Real services rarely talk to a single static hostname. You call regional endpoints (`eu.prices.example`, `us.prices.example`), ephemeral pod IPs (`10.0.3.7`), or blue/green deployments. When those callees aren't instrumented, a service map only sees `server.address`—turning one logical dependency into a clutter of separate boxes:

```text
Without peer.service (one node per host):
  price-fetcher ─┬─▶ eu.prices.example  (1x)
                 ├─▶ us.prices.example  (1x)
                 └─▶ fx.example         (1x)

With peer.service (one node per logical service):
  price-fetcher ─┬─▶ price-api          (2x)
                 └─▶ fx-rates           (1x)
```

Two attributes describe the remote side of a `CLIENT` call, and they answer different questions:

| Attribute | Question answered | Example |
|---|---|---|
| `server.address` | *Where* did the network socket connect? | `eu.prices.example`, `10.0.3.7` |
| `peer.service` | *Which logical service* lives behind that address? | `price-api` |

Here is how a notification worker groups two regional SMTP relays under one logical dependency while keeping each host visible for debugging:

```python
def send_email(host: str, peer: str) -> None:
    with tracer.start_as_current_span("POST", kind=SpanKind.CLIENT) as span:
        span.set_attribute("server.address", host)   # e.g. smtp-eu.mail.example
        span.set_attribute("peer.service", peer)     # e.g. mail-relay
        ...
```

Always keep **both** attributes. `peer.service` gives your service map and dependency dashboards one clean node for `mail-relay`, while `server.address` lets you filter down to `smtp-eu.mail.example` the moment only the EU region starts timing out.

### Common traps

- **Replacing `server.address` with `peer.service`.** If you overwrite `server.address` with `"price-api"`, you lose the real hostname needed to isolate single-region or single-host failures.
- **Using `peer.service` on an already-instrumented callee with a different name.** When the callee emits its own `SERVER` spans, the map names the node from the callee's `service.name`. Use the same name in `peer.service` so client and server views never disagree.
- **Putting a queue or topic name in `peer.service`.** Topics and queues are broker destinations, not services—they use `messaging.destination.name`, which you'll see in the next lesson.

> [!NOTE]
> `peer.service` is specifically for callees you **cannot** instrument yourself—third-party APIs, managed databases, or external teams' services.

## Try it

1. Run `starter.py` first and open the **Map** tab: you'll see three bare hostnames (`eu.prices.example`, `us.prices.example`, `fx.example`).
2. Add a `peer: str` parameter to `http_get` and set `peer.service` on the `CLIENT` span (keep `server.address` untouched).
3. Update the three calls in `refresh prices` to pass `"price-api"` for both prices hosts and `"fx-rates"` for `fx.example`, then press **Run** (`⌘ Enter`).

### What to look for

- **Map tab**: The three hostname boxes collapse into two logical external dependencies: `price-api` (called `2×`) and `fx-rates` (called `1×`).
- **Traces tab**: Click the `price-api` arrow on the map (or open the trace directly) and inspect the two `GET` spans—each still preserves its exact regional `server.address`.
