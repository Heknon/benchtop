---
title: No emails since the deploy
summary: The email worker is up and logs nothing, but no order emails go out.
kind: incident
minutes: 12
concepts: [topic-routing, bindings, unroutable, key-metrics]
assumes: [Topic routing with wildcards, The metrics that matter]
tools: [victoriametrics:dashboards, victoriametrics:explore]
incident:
  duration_s: 900
  timeline:
  - at: 0
    load: 40
  - at: {min: 150, max: 420}
    fault: true
    set:
      orders: {routing_key: "order.created.v2.{region}"}
hints:
- The email worker is idle. Is anything arriving in its queue?
- Compare the publish rate into `email` with the rate into `billing`.
- Look at each queue's bindings and at the routing keys being published.
quiz:
  questions:
  - id: start
    kind: time
    prompt: When did emails stop? (to the minute)
    tolerance_s: 60
  - id: cause
    prompt: Where is the cause?
    options:
    - {id: binding, label: "The `email` queue's binding no longer matches the routing keys"}
    - {id: worker, label: The email worker crashed}
    - {id: queue, label: "The `email` queue was deleted"}
    - {id: broker, label: The node hosting `email` is down}
    answer: binding
    explanation: The worker is fine and the queue exists; nothing reaches it.
  - id: mechanism
    prompt: What changed?
    options:
    - {id: key, label: "The publisher now uses `order.created.v2.<region>`; `*` matches exactly one word, so `order.created.*` stops matching while `order.created.#` still does"}
    - {id: exchange, label: The publisher switched to another exchange}
    - {id: ttl, label: Messages expire before email consumes them}
    - {id: perms, label: The email user lost read permission}
    answer: key
    explanation: >-
      `*` matches exactly one word and `#` matches zero or more. Billing,
      shipping and reporting bound with `order.created.#` and still get every
      order; email bound with `order.created.*` and gets nothing. No error
      anywhere: a message routed to no queue at all would be dropped, but
      here the others still take it.
  - id: evidence
    kind: query
    backend: victoriametrics
    language: metricsql
    prompt: Write a query that returns email's processing rate as a fraction of billing's (1 means email keeps up, 0 means it gets nothing).
    must_include: [email, billing]
    expect:
      value: {lt: 0.5}
    hint: Divide email's processed rate by billing's, with a short rate window (`[1m]` or `[2m]`) so the old traffic doesn't dilute it.
    placeholder: sum(rate(pipeline_processed_total{role="email"}[2m])) / sum(rate(...billing...))
    explanation: Email gets nothing while billing gets every order.
    must_match:
    - pattern: \b(rate|increase|irate)\s*\(
      message: Counters only go up; take their `rate()` over a short window.
sources:
- "target/plugins/rabbit-3.13.7/ebin/rabbit_exchange_type_topic.beam"
- "metric:rabbitmq_global_messages_unroutable_dropped_total"
---

**#notifications, 14:20**: *"no order emails since the 14:00 deploy. The email
worker is up and logs nothing."*

Orders are still coming in, customers are being billed, and the notification
service looks green on every health check—zero errors, zero restarts, zero
CPU. When a service goes silent without throwing an exception, teams often
waste twenty minutes tailing worker logs that will never print a line.

## How to investigate

Trace the path of an order from publisher to consumer and pinpoint exactly
where the trail goes cold:

- **Did orders stop altogether, or only for email?** Compare incoming and
  processing rates across `email`, `billing`, `shipping`, and `reporting` in
  **Grafana** or **Explore** (MetricsQL).
- **Are messages piling up unread, or never entering the queue?** Open the
  **Management UI** → **Queues** and check `email`'s ready count, consumer
  count, and publish-in rate.
- **If the exchange is receiving orders, why aren't they reaching `email`?**
  Inspect the `orders` exchange in the **Management UI**—compare how each
  queue is bound and what traffic is actually arriving on the exchange.

## Your job

1. Press **Start incident**. Observe the healthy baseline for a few minutes,
   then catch the moment email traffic drops off. The incident runs for 15
   minutes.
2. Find **when** emails stopped, **where** the break in the path is, and
   **what** changed.
3. Prove the drop with a MetricsQL query in **Explore**.

> [!TIP]
> "Nothing in the logs" is evidence too: the worker isn't failing, it isn't
> receiving. Follow the message from the publisher to the queue.
