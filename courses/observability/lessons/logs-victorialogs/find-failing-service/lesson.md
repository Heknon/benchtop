---
title: Find the failing service
summary: Checkouts are failing. Use Grafana Explore and LogsQL to find which service's own logs show the fault.
kind: quiz
minutes: 10
concepts: [Grafana Explore, VictoriaLogs data source, log volume, root cause, trace_id]
assumes: [LogsQL field filters, LogsQL stats by]
sources:
  - "backends/victorialogs/plugin.yaml"
  - "backends/victorialogs/collector.yaml"
tools: ["victorialogs:grafana", "victorialogs:explore"]
scenario:
  chaos:
    payments: {error_rate: 0.4}
  note: One of the shop's services has started failing. The other faults have been cleared. Give it a minute to show up in the logs.
quiz:
  questions:
    - id: source
      prompt: Which service is the **source** of the failures?
      options:
        - {id: storefront, label: storefront}
        - {id: checkout, label: checkout}
        - {id: inventory, label: inventory}
        - {id: payments, label: payments}
      answer: payments
      explanation: "storefront and checkout log errors too, but theirs are about a call that failed (`HTTP 502`, `payment failed`). payments' ERROR lines are about payments itself: nothing below it failed."
      hint: "Count ERROR lines per shop service with `service.name:in(storefront, checkout, inventory, payments) severity_text:=ERROR | stats by (service.name) count()`, then read what each service's errors actually say."
    - id: message
      prompt: "What is the exact message (`_msg`) of the source service's new ERROR lines?"
      input: text
      answer: injected fault
      explanation: "The shop logs `injected fault` whenever its chaos setting fails a request. The message stays constant and the details go in fields, so you can search for it and count it."
      hint: "`service.name:=<the source> severity_text:=ERROR`, and look at `_msg`."
    - id: rate
      prompt: "Those lines carry a field with the configured fault rate. What is the value of `app.chaos.error_rate`?"
      input: text
      answer: "0.4"
      explanation: "Attributes passed with `extra={...}` become fields. 0.4 means 40% of payments requests fail on purpose."
      hint: "Expand one of the lines in Grafana to see all of its fields, or add `| fields _msg, app.chaos.error_rate`."
    - id: affected
      prompt: Which services now log ERROR lines because of the fault?
      multiple: true
      options:
        - {id: storefront, label: storefront}
        - {id: checkout, label: checkout}
        - {id: inventory, label: inventory}
        - {id: payments, label: payments}
      answer: [storefront, checkout, payments]
      explanation: "The failure travels up the call chain: payments fails, checkout logs `payment failed`, storefront logs `checkout failed ... HTTP 502`. inventory isn't on the failing path."
      hint: "`_time:5m severity_text:=ERROR | stats by (service.name) count() errors`"
    - id: last
      prompt: "Take one `injected fault` line and pull every line with its `trace_id`, oldest first. Which line comes **last**?"
      options:
        - {id: fault, label: "payments: injected fault"}
        - {id: payfail, label: "checkout: order ...: payment failed"}
        - {id: checkout, label: "storefront: checkout failed for user ...: HTTP 502"}
        - {id: inv, label: "checkout: order ...: stock reservation failed"}
      answer: checkout
      explanation: "storefront is the first service in and the last one out: it writes its error after checkout's 502 comes back. Reading a trace's logs in time order shows how a failure moved through the system."
      hint: "`_time:5m trace_id:=\"<id>\" | sort by (_time)`"
hints:
  - "In Explore, pick the **VictoriaLogs** data source, type LogsQL in the query field and press **Shift + Enter**. The time picker sets the range, so you don't need a `_time` filter."
  - "Errors from a service that called something else usually describe the call. Look for the service whose errors don't."
---

Users are reporting failed checkouts. A fault has been injected somewhere in the shop, and your job is to pinpoint **where** it originates using only logs.

## Why error counts alone can mislead you

In a multi-service call chain, failures travel **upward**:

```text
storefront ──▶ checkout ──┬──▶ inventory
                          └──▶ payments
```

When a downstream service fails, every upstream caller typically logs an `ERROR` too—about the failed HTTP call (`HTTP 502`, `payment failed`, etc.). That means the service with the *most* errors is often a **victim**, not the **root cause**. The true source is the deepest service whose error messages describe an internal problem rather than a failed downstream call.

## Using Grafana Explore with VictoriaLogs

Open **Grafana Explore** below with the **VictoriaLogs** data source selected, type LogsQL into the query box, and press **Shift + Enter**:

- **Time picker:** Grafana automatically injects the selected time range into your query, so you don't need to type `_time:5m` manually (just pick **Last 5 minutes** or **Last 15 minutes** in the top-right).
- **Log volume histogram:** sits above the log list and splits lines by severity over time—a newly injected fault shows up as a clear step increase in red `ERROR` bars.
- **Field inspection:** click any log row to expand all of its structured OTLP fields (`service.name`, `trace_id`, `app.*` attributes) and click the `+` / `-` magnifying-glass icons to filter in or out.
- **Stats view:** adding `| stats by (...)` automatically switches Explore to a table or graph.

> [!NOTE]
> The VictoriaLogs Grafana plugin downloads on first start. If Explore doesn't list VictoriaLogs yet, open **VMUI** (VictoriaLogs' built-in UI)—it runs the exact same LogsQL queries.

## A 3-step triage method

1. **Count errors per service** to map the blast radius:
   ```logsql
   severity_text:=ERROR | stats by (service.name) count() errors | sort by (errors desc)
   ```
2. **Read each affected service's messages and fields.** Ignore lines that complain about a downstream call; focus on the service whose own `_msg` reports a local failure, then expand one row to inspect its `app.*` attributes.
3. **Trace one failure end-to-end.** Copy a `trace_id` from the root-cause error and pull every line for that trace oldest-first:
   ```logsql
   trace_id:="<paste-trace-id>" | sort by (_time)
   ```
   Reading the lines in chronological order shows how the fault entered the leaf service and cascaded back out to the edge.

## Try it

Give the injected fault about 30–60 seconds to show up in the logs, then use **Grafana Explore** and the 3-step method above to answer the investigation questions below.

**What to look for:** a sudden step up in `ERROR` volume on the histogram, three affected services in your `stats` breakdown (with one service untouched), a consistent internal error message carrying a custom `app.chaos.*` field, and a clear chronological cascade when you sort one `trace_id` by `_time`.

> [!NOTE]
> When you finish, click **Clear faults** in the Scenario drawer (or switch to another lesson) to stop the injected failures.

