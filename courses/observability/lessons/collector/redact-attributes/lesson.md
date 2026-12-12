---
title: Redacting sensitive attributes
summary: Delete card numbers and hash email addresses before telemetry leaves your network.
kind: collector
filename: collector.yaml
minutes: 7
concepts: [attributes processor, PII, hashing]
assumes: [Collector pipelines]
sources:
  - "deploy/collector/base.yaml"
  - "target/opentelemetry-collector-contrib/processor/attributesprocessor/config.go#Config"
runtime:
  service: payments
collector:
  settle_s: 2
checks:
  - id: no-card
    type: span
    title: No span carries `app.card.number`
    where: {attributes: {app.card.number: "*"}}
    count: {max: 0}
  - id: hashed
    type: span
    title: "`user.email` is replaced by a hash on every `charge` span"
    where: {name: charge, attributes: {user.email: "~^[0-9a-f]{40,64}$"}}
    count: {min: 10}
  - id: kept
    type: span
    title: Useful attributes like `app.payment.amount` survive
    where: {name: charge, attributes: {app.payment.amount: "*"}}
    count: {min: 10}
hints:
  - "Define an `attributes` processor (for example `attributes/scrub`) with an `actions:` list, and wire it into `service.pipelines.traces.processors` before `batch`."
  - "Each item in `actions:` specifies a `key:` (the exact attribute name) and an `action:` (`delete` removes it; `hash` replaces its value with a SHA-256 hex digest)."
  - "Use `action: delete` on `app.card.number` and `action: hash` on `user.email`, leaving `app.payment.amount` intact."
---

Telemetry gets copied everywhere: trace backends, Grafana panels, exported JSON attached to incident tickets, and screenshots pasted into Slack. Once raw credit card numbers, session tokens, or customer emails leave your network, cleaning them up across every downstream store is a compliance nightmare.

The Collector is the last choke point you control before data leaves your environment. Even if an application accidentally logs sensitive attributes, the **`attributes` processor** lets you scrub or pseudonymize them in flight.

## Delete vs. hash

Not all sensitive fields need the same treatment:

```text
Before (incoming span)                 After (attributes processor)
─────────────────────────────          ────────────────────────────────────────
auth.token      = "sk_live_9f8..."  ──▶ (removed by action: delete)
client.ip       = "203.0.113.42"    ──▶ client.ip = "a94a8fe5ccb19ba61c4c..."
order.currency  = "USD"             ──▶ order.currency = "USD" (untouched)
```

- **`delete`** removes the attribute completely. Use this for secrets or regulated values (card numbers, bearer tokens, passwords) that have zero diagnostic value.
- **`hash`** replaces the value with a deterministic SHA-256 hex digest. The same input always produces the same hash, so you can still ask *"are all these failures hitting the same customer?"* without exposing who that customer is.

Here is a parallel example scrubbing an auth token and hashing a client IP:

```yaml
processors:
  attributes/pii:
    actions:
      - key: auth.token
        action: delete
      - key: client.ip
        action: hash
```

Actions run in order. Other supported actions include:

| Action | Behavior |
|---|---|
| `delete` | Removes the attribute if present |
| `hash` | Replaces the value with its SHA-256 hex hash |
| `insert` | Adds the key only if it does not already exist |
| `update` | Overwrites the key only if it already exists |
| `upsert` | Inserts or overwrites unconditionally |
| `extract` | Extracts named regex capture groups into new attributes |

> [!NOTE]
> The `attributes` processor works on a **deny-list** of known keys. If you can't enumerate every sensitive attribute in advance, look at the `redaction` processor instead—it takes an **allow-list** of permitted keys, drops everything else, and can regex-mask values like credit card patterns.

## Common traps

> [!WARNING]
> The `attributes` processor only modifies **span** (or log/metric) attributes—not **resource** attributes like `service.name` (those belong to the `resource` or `transform` processor). Also remember to list your processor in `service.pipelines.traces.processors` before `batch`, or it will never run.

## Try it

`traffic.py` sends 12 `charge` spans from the `payments` service. Each span carries `app.card.number`, `user.email`, and `app.payment.amount`.

Add an `attributes` processor that deletes `app.card.number` and hashes `user.email`, then add it to the `traces` pipeline.

**What to look for:** click a few `charge` spans in the **Traces** tab. `app.card.number` should be completely gone, `user.email` should be a 64-character hex string (and notice that repeated customers produce the exact same hash), and `app.payment.amount` should still be readable.

