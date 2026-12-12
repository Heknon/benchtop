---
title: Services, transactions and the service map
summary: Find your way around Kibana APM, from the service list down to a service's transactions and who it calls.
kind: quiz
minutes: 7
concepts: [service inventory, transaction, transaction group, service map]
assumes: [What a trace and a span are]
sources:
  - "backends/elastic/plugin.yaml"
  - "backends/elastic/collector.yaml"
tools: ["elastic:apm", "elastic:service-map"]
quiz:
  questions:
    - id: transaction
      prompt: "In Elastic APM, what is a **transaction**?"
      options:
        - {id: trace, label: A whole trace, across all services}
        - {id: server, label: "The entry span of a service: the server span that starts its work for a request"}
        - {id: any, label: Any span with a duration over 1 ms}
        - {id: db, label: A database transaction}
      answer: server
      explanation: "APM Server turns each service's incoming (server or consumer) spans, and every root span, into transactions, and everything inside them into spans. One trace through the shop has a transaction per service it touched."
      hint: Open one service and look at what the Transactions table lists. Are those requests it received, or calls it made?
    - id: inventory-groups
      prompt: "Open **inventory**. Which transaction groups does it have from shop traffic?"
      multiple: true
      options:
        - {id: stock, label: "GET /stock"}
        - {id: reserve, label: "POST /reserve"}
        - {id: charge, label: "POST /charge"}
        - {id: products, label: "GET /api/products"}
      answer: [stock, reserve]
      explanation: "A transaction group is every transaction with the same name. inventory serves stock lookups for the storefront and reservations for checkout."
      hint: Services → inventory → Transactions.
    - id: slowest
      prompt: "Open **storefront**. Roughly how much slower is `POST /api/checkout` than `GET /api/products`, on average?"
      options:
        - {id: same, label: "About the same"}
        - {id: x3, label: "About 3×"}
        - {id: x10, label: "About 10×"}
        - {id: x30, label: "About 30×"}
      answer: x3
      explanation: "Around 150 ms against 50 ms. /api/checkout waits for checkout, which waits for inventory and payments in turn; /api/products only asks inventory for stock."
      hint: Compare the latency column in the storefront's Transactions table.
    - id: checkout-calls
      prompt: "Which services does **checkout** call?"
      multiple: true
      options:
        - {id: storefront, label: storefront}
        - {id: inventory, label: inventory}
        - {id: payments, label: payments}
      answer: [inventory, payments]
      explanation: "checkout reserves stock in inventory, then charges the card through payments. The service map draws exactly these edges, worked out from the spans' parent/child links across services."
      hint: Open the service map and look at checkout's outgoing arrows, or open one checkout trace and look at which services appear below it.
    - id: leaves
      prompt: "Which services call no other shop service?"
      multiple: true
      options:
        - {id: storefront, label: storefront}
        - {id: checkout, label: checkout}
        - {id: inventory, label: inventory}
        - {id: payments, label: payments}
      answer: [inventory, payments]
      explanation: "inventory and payments are leaves. They still have outgoing spans (a simulated database and a simulated payment provider), but those are dependencies, not instrumented services."
      hint: On the map, which service nodes have no arrows leaving them toward another service?
hints:
  - "Start at Kibana → Observability → APM → **Services** to see every `service.name` reporting traces, along with latency, throughput, and failed transaction rate."
  - "Click a service name to open its Overview and **Transactions** table—each row is a transaction group named after an incoming server span."
  - "Open the **Service map** (or expand a single `POST /api/checkout` trace waterfall) to see outgoing arrows from each service and identify leaves that call no other instrumented service."
---

You just got paged about a checkout slowdown in a microservices shop you have never touched before. Before you grep logs or dig into code, you need a map: which services exist, which endpoints each one owns, and who calls whom. Kibana APM builds that view automatically from distributed traces.

## How OpenTelemetry maps into Elastic APM

OpenTelemetry treats everything as a **span**. Elastic APM splits those spans into two tiers so the UI can distinguish "work a service was asked to do" from "sub-operations it performed while doing it":

```text
Incoming request
  │
  ▼
[api-gateway]  POST /orders       ◄── OTel SERVER span   → Elastic "transaction"
  ├─ serialize-body               ◄── OTel INTERNAL span → Elastic "span"
  └─ HTTP POST auth/verify        ◄── OTel CLIENT span   → Elastic "span"
       │
       ▼
     [auth]    POST /verify       ◄── OTel SERVER span   → Elastic "transaction"
       └─ SELECT users            ◄── OTel CLIENT span   → Elastic "span"
```

One end-to-end trace therefore contains **one transaction per service it passed through**, with all internal and outgoing calls nested inside as spans.

| OpenTelemetry concept | Elastic APM equivalent |
| --- | --- |
| Server, consumer, or root span | **Transaction** (`processor.event: "transaction"`) |
| Every other child span (client, internal, producer) | **Span** (`processor.event: "span"`) |
| Server span name (e.g. `POST /verify`) | `transaction.name`, rolled up into a **transaction group** |
| Span status `ERROR` or HTTP 5xx | `event.outcome: "failure"` |
| Custom string attribute (e.g. `app.user.tier`) | `labels.app_user_tier` (numeric → `numeric_labels.*`) |

## Navigating APM: inventory, groups, and map

1. **Service inventory** (**APM → Services**): one row per `service.name` showing average/p95 latency, throughput (transactions per minute), and failed transaction rate. Use this to spot which services exist and where traffic concentrates.
2. **Service overview & Transactions**: clicking a service opens its latency/throughput charts and its **Transactions** table. Every request with the same `transaction.name` is rolled into one **transaction group**, making it easy to compare fast endpoints against slow ones on the same service.
3. **Service map**: Kibana reads parent/child links across spans to draw directed edges between services.

> [!WARNING]
> **Services vs. dependencies**: A leaf service can still make outgoing calls to a database or third-party API. If that downstream target isn't instrumented with its own `service.name`, APM shows it as a **dependency** rather than a service node.

> [!NOTE]
> The Service map requires a trial or paid Elastic license in self-managed Kibana. If Kibana prompts you to upgrade, start a free 30-day trial under **Stack Management → License Management**, or answer the topology questions from a trace waterfall instead—every service a request touches appears in the waterfall.

## Try it

Open **Kibana APM** below. Start on the **Services** inventory, click into individual services to inspect their **Transactions** tables, and then open the **Service map** to trace how requests flow through the shop.

**What to look for:**
- Which endpoints appear under each service's **Transactions** tab, and how their latencies compare.
- Which services have outgoing edges to other shop services, and which sit at the leaves of the call graph.
- Use what you observe to answer the five quiz questions.

