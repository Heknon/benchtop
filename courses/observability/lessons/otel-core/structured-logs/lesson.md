---
title: Structured logs
summary: Keep the message constant and put the variables in attributes, so logs can be grouped, filtered and counted.
kind: code
minutes: 8
concepts: [structured logging, log attributes, extra]
assumes: [Python logging]
sources:
  - "target/opentelemetry-python/opentelemetry-sdk/src/opentelemetry/sdk/_logs/_internal/__init__.py#LoggingHandler"
  - "scenarios/shop/app.py#apply_chaos"
  - "backends/victorialogs/collector.yaml"
runtime:
  service: order-service
checks:
  - id: constant
    type: log
    title: "Every order logs the same message: `order placed`"
    body: order placed
    count: {min: 4}
  - id: attrs
    type: log
    title: The order details are attributes (`app.order.id`, `app.order.total`, `app.user.id`)
    body: order placed
    attributes: {app.order.id: "*", app.order.total: "*", app.user.id: "*"}
    count: {min: 4}
  - id: typed
    type: log
    title: "`app.order.total` stays a number"
    body: order placed
    attributes: {app.order.total: {gt: 0}}
    count: {min: 4}
  - id: no-baked-values
    type: log
    title: No values baked into any message
    body: "~\\d"
    count: {max: 0}
hints:
  - "Replace both f-strings with short constant event names, and pass the dynamic variables in `extra={...}`."
  - "For placed orders, use `log.info(\"order placed\", extra={\"app.order.id\": order_id, \"app.order.total\": total, \"app.user.id\": user})` — keep `total` as a number, not a formatted string."
  - "Make the warning message constant too: `log.warning(\"payment declined\", extra={\"app.order.id\": order_id, \"app.order.total\": total})` so no numbers appear in any log body."
---

When an incident hits at 3 AM, you search your logs and get 50,000 free-text lines like `uploaded report.pdf (48210 bytes) for u-91`. You can't filter for files over 1 MB without a fragile regex, and your log backend sees 50,000 distinct messages instead of one recurring event.

**Structured logging** splits every log record into two parts: a **constant message body** (the event name) and **typed attributes** (the event data):

```text
log.info("upload completed", extra={"app.file.bytes": 48210, "app.user.id": "u-91"})
         └───────┬────────┘         └──────────────────────┬────────────────────┘
           Body (constant)            Attributes (typed: int, str — queryable)
```

Compare how the two styles behave in Python with the OpenTelemetry logging bridge:

```python
# Avoid: every upload produces a unique string that requires regex parsing
log.info(f"uploaded {filename} ({size_bytes} bytes) for {user}")

# Prefer: constant event name + typed attributes via extra=
log.info("upload completed", extra={
    "app.file.name": filename,
    "app.file.bytes": size_bytes,  # stays an int, not a string
    "app.user.id": user,
})
```

| Question / Operation | f-string log | Constant body + attributes |
|---|---|---|
| Unique message templates | Thousands (one per event) | One (`upload completed`) |
| "How many uploads failed today?" | Regex scan over raw text | `count` where `body = "upload rejected"` |
| "Uploads larger than 1 MB" | Fragile regex + cast | `WHERE app.file.bytes > 1000000` |
| Alerting on a log pattern | Breaks on format tweaks | Exact match on body |

> [!TIP]
> Follow the same dotted, namespaced naming convention as span attributes (`app.order.id`, `app.user.id`). Using identical attribute names across spans and logs lets you query both signals with one filter.

### Common traps

- **Formatting numbers into strings inside `extra`.** Writing `"app.file.bytes": f"{size_bytes}"` destroys numeric typing — range queries like `> 100` stop working. Pass raw `int`, `float`, or `bool` values.
- **Leaving variables baked into warning or error messages.** Error paths need constant bodies just as much as happy paths so you can group failures reliably.
- **Logging without context — or logging secrets.** A bare `"error occurred"` is useless; on the flip side, never put tokens, passwords, or card numbers into `extra` because logs are widely replicated.

## Try it

The starter logs both declined payments and placed orders with f-strings.

1. Rewrite the `log.warning(...)` call to use a constant message (e.g. `"payment declined"`) and pass `app.order.id` and `app.order.total` in `extra`.
2. Rewrite the `log.info(...)` call to log `"order placed"` with `app.order.id`, `app.order.total` (as a number), and `app.user.id` in `extra`.

### What to look for

Open the **Logs** tab after running. Every row should have a clean constant message (`order placed` or `payment declined`) with no numbers in the body, and its attributes displayed as typed chips underneath.
