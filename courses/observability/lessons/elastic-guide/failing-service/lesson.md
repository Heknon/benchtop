---
title: Find the failing service
summary: Checkouts are failing. Follow failed transactions through Kibana APM to the service that causes them.
kind: quiz
minutes: 10
concepts: [failed transaction rate, event.outcome, errors vs failures, root cause]
assumes: [Kibana APM transactions, Reading a trace waterfall]
sources:
  - "backends/elastic/plugin.yaml"
  - "backends/elastic/collector.yaml"
tools: ["elastic:apm", "elastic:service-map", "elastic:discover"]
scenario:
  chaos:
    payments: {error_rate: 0.4}
  note: One of the shop's services has started failing. The other faults have been cleared. Give it a minute to show up in Kibana.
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
      explanation: "storefront and checkout fail too, but only because the call below them failed. In a failed trace, payments' transaction is the deepest one marked as failed: nothing it calls has failed."
      hint: Open a failed `POST /api/checkout` trace and walk down the waterfall to the last failed transaction.
    - id: status
      prompt: "Which HTTP status code does the source service return for the failing requests? (the number)"
      input: text
      answer: "503"
      explanation: "503 Service Unavailable. checkout turns it into a 502 for storefront, which returns 502 to the user: the original code only survives on the deepest span."
      hint: "Look at `http.response.status_code` on the source service's failed transactions."
    - id: rate
      prompt: "Roughly what **failed transaction rate** does Kibana show for that service now?"
      options:
        - {id: r2, label: "about 2%"}
        - {id: r20, label: "about 20%"}
        - {id: r40, label: "about 40%"}
        - {id: r100, label: "100%"}
      answer: r40
      explanation: "The fault fails 40% of payments requests. checkout's rate matches it (every payment failure fails the order), while storefront's is lower because its product listing doesn't involve payments."
      hint: It's on the service inventory and on the service's Overview.
    - id: errors-tab
      prompt: "The source service's **Errors** tab includes `CardDeclined: card declined by issuer` and `RuntimeError: <service> is having a bad day (injected fault)`. Which one is the incident?"
      options:
        - {id: runtime, label: "`RuntimeError`"}
        - {id: declined, label: "`CardDeclined`"}
        - {id: both, label: "Both equally"}
      answer: runtime
      explanation: "About 2% of cards are declined in normal traffic, so `CardDeclined` was there before the incident and didn't grow (it even drops a little: requests that fail on the injected fault never reach the card issuer). Always compare against what's normal: the new error group, and the one whose count follows the failure rate, is the incident."
      hint: Look at each group's occurrences over time. Which one was already there an hour ago?
hints:
  - "Start on the **APM → Services** inventory and compare each service's **Failed transaction rate**."
  - "Open a failed `POST /api/checkout` trace from **storefront** and walk down the waterfall to find the deepest failed transaction whose children all succeeded."
  - "Inspect that service's transaction metadata for `http.response.status_code`, then check its **Errors** tab to see which exception group spiked with the incident."
---

Users are reporting failed checkouts. A fault is already active somewhere in the shop, and your job is to isolate the **source** service—not just the symptoms.

## Why multiple services turn red at once

In a synchronous call chain, failures bubble upward. When a leaf service returns an error, its caller usually fails too, often rewriting the HTTP status code along the way:

```text
[web]       POST /cart   ──► HTTP 502  (failure — victim)
  └─ [orders]    POST /quote ──► HTTP 502  (failure — victim)
       └─ [tax-calc]  POST /rate  ──► HTTP 503  (failure — SOURCE; children OK)
```

Looking only at the service list can mislead you in two ways:
1. **Callers look broken** even though their own code is fine.
2. **Failure rates get diluted** on multi-endpoint services. If `web` serves both `/catalog` (healthy) and `/cart` (failing 40%), `web`'s overall failure rate looks much lower than `tax-calc`'s 40%.

## Failed transactions vs. Errors

Kibana APM surfaces two related but distinct failure signals:

| Signal | Where it comes from | Watch out for |
| --- | --- | --- |
| **Failed transaction rate** | Share of transactions with `event.outcome: "failure"` (HTTP 5xx or span status `ERROR`) | Client errors (4xx) usually remain `success` unless the span is explicitly marked `ERROR` |
| **Errors tab** | Exceptions explicitly recorded on spans, grouped by type and message | Includes **background noise** from normal traffic—not every error group is part of the incident |

## A reliable triage workflow

1. **Scan the service inventory**: note which services show an elevated failed transaction rate.
2. **Grab a failed trace from the edge**: open **storefront → Transactions → `POST /api/checkout`**, filter or step to a failed trace sample, and open the waterfall.
3. **Walk to the bottom of the red**: follow the failed transactions downward. The **source** is the deepest failed transaction whose children all succeeded. Check its `http.response.status_code`—the original status code only survives here before upstream services wrap it in a 502.
4. **Separate signal from baseline in the Errors tab**: open the source service's **Errors** tab and check the occurrence timeline for each error group.

> [!WARNING]
> Never assume the first exception you see in the **Errors** tab caused the outage. Always check whether an error group was already occurring steadily before the incident started; the real culprit is the new group (or the one whose spike matches the failure-rate jump).

> [!NOTE]
> When you finish, click **Clear faults** in the **Scenario** drawer (or move to another lesson) so the injected fault doesn't carry over.

## Try it

Open **Kibana APM** below (give the fault about a minute to appear in the charts) and trace the failing checkouts back to their source.

**What to look for:**
- Which service is the deepest failing transaction in a failed checkout trace, and what HTTP status code it returns.
- Its current **Failed transaction rate** on the service overview.
- Which error group on its **Errors** tab matches the incident versus normal background traffic.

