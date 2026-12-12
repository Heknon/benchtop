---
title: Alert on checkout latency
summary: Create an APM latency threshold rule that fires when checkout's p95 gets too slow.
kind: task
minutes: 8
concepts: [alerting rule, latency threshold, rule type]
assumes: [Kibana APM, Percentiles]
sources:
  - "backends/elastic/plugin.yaml"
  - "backends/elastic/collector.yaml"
tools: ["elastic:apm"]
checks:
  - id: rule
    type: backend
    backend: elastic
    verify: kibana_rule
    title: "An APM **Latency threshold** rule named “Checkout latency”"
    name_contains: Checkout latency
    rule_type: apm.transaction_duration
hints:
  - "Open **Kibana APM → checkout → Alerts and rules → Create threshold rule → Latency** so the service is pre-filled for you (or go to **Observability → Alerts → Manage rules → Create rule → Latency threshold**)."
  - "Set the condition to **95th percentile** above **300 ms** for the last **5 minutes** on transaction type `request`."
  - "Name the rule **Checkout latency** and save. Make sure you chose the **Latency threshold** (`apm.transaction_duration`) rule type—a generic Elasticsearch query rule won't pass the check."
---

A dashboard only helps when someone is staring at it. At 3 a.m., nobody is watching Kibana—so you need an **alerting rule** that evaluates your latency budget on a schedule and raises an alert before users start complaining.

## How Kibana alerting rules work

An alerting rule runs a lightweight check on a recurring interval, evaluates a rolling window of telemetry, and transitions between **OK** and **Active** (firing optional notification actions like Slack or PagerDuty):

```text
Every check interval (e.g. 1 minute)
  │
  ▼
Evaluate checkout transactions over rolling window ("last 5 minutes")
  │
  ▼
p95 latency > 300 ms? ──► YES: Alert becomes Active (+ trigger actions)
                      └──► NO:  Alert stays OK (or Recovers if previously active)
```

For APM data, Kibana ships purpose-built rule types that already understand services and transaction types:

| Rule type | Fires when |
| --- | --- |
| **Latency threshold** | A percentile (or average) of transaction latency exceeds your limit |
| **Failed transaction rate threshold** | The percentage of failed transactions crosses a threshold |
| **Error count threshold** | More than N recorded exceptions occur in the window |
| **Anomaly** | Machine learning detects unusual latency or throughput (requires license) |

## Designing thresholds that avoid alert fatigue

Badly tuned alerts get muted within a week. Three choices keep this rule actionable:
- **Use p95 instead of average**: averages hide slow tails, while p99.9 pages on a single garbage-collection pause.
- **Leave headroom above baseline**: `checkout` normally runs around ~90 ms p95. Setting a threshold at 110 ms pages on ordinary traffic jitter; 300 ms (~3× normal) catches genuine degradation.
- **Smooth with a 5-minute window**: evaluating over the last 5 minutes filters out brief 10-second blips so you only alert on sustained slowdowns.

> [!WARNING]
> Pick the built-in **Latency threshold** (`apm.transaction_duration`) rule type—not a generic Elasticsearch query or ES|QL rule. Creating it from the **checkout** service page pre-selects the right rule type and service for you.

## Create the rule

1. Open **Kibana APM → checkout → Alerts and rules → Create threshold rule → Latency**.
2. Configure the condition:

   | Field | Value |
   | --- | --- |
   | Service | `checkout` |
   | Transaction type | `request` |
   | Environment | All |
   | When | 95th percentile |
   | Is above | 300 ms |
   | For the last | 5 minutes |

3. Name the rule **Checkout latency** and click **Save**. You can skip notification actions—active alerts still appear under **Observability → Alerts**.

## Try it

Save the rule in Kibana and press **Check** here to verify it.

**What to look for:**
- Your **Checkout latency** rule listed under **Observability → Alerts → Manage rules** with status **OK**.
- A clear rule preview graph showing `checkout`'s current p95 well below the 300 ms threshold line.

> [!TIP]
> Want to watch it fire for real? Inject **500 ms** of latency on `inventory` in the **Scenario** drawer. Because `checkout` waits synchronously on `inventory`, its p95 will cross 300 ms within a few minutes and trigger the alert. Clear the fault afterwards and watch the alert recover to **OK**.

