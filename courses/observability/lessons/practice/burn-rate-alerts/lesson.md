---
title: Burn-rate alerts
summary: Create a Grafana alert that pages when the storefront burns its error budget fast, checked over a long and a short window.
kind: task
minutes: 15
concepts: [burn rate, multi-window alert, error budget, symptom-based alerting, Grafana alerting]
assumes: [Error budgets, Grafana Explore]
sources:
  - "target/opentelemetry-python-contrib/instrumentation/opentelemetry-instrumentation-fastapi/src/opentelemetry/instrumentation/fastapi/__init__.py#FastAPIInstrumentor"
  - "target/opentelemetry-python/opentelemetry-semantic-conventions/src/opentelemetry/semconv/metrics/http_metrics.py#HTTP_SERVER_REQUEST_DURATION"
  - "backends/victoriametrics/plugin.yaml"
  - "backends/victoriametrics/collector.yaml"
tools: ["victoriametrics:grafana", "victoriametrics:explore"]
checks:
  - id: rule
    type: backend
    backend: victoriametrics
    verify: grafana_alert_rule
    title: "A Grafana alert rule with “burn rate” in its title"
    title_contains: burn rate
  - id: ratio
    type: backend
    backend: victoriametrics
    verify: grafana_alert_rule
    title: "Its queries compute the storefront's 5xx ratio from rates"
    title_contains: burn rate
    expr_contains: ["rate(", "5..", "storefront"]
  - id: windows
    type: backend
    backend: victoriametrics
    verify: grafana_alert_rule
    title: "It checks a long window (`[1h]`) and a short window (`[5m]`)"
    title_contains: burn rate
    expr_contains: ["[1h]", "[5m]"]
hints:
  - "Go to **Grafana → Alerting → Alert rules → New alert rule** and give it a title containing `burn rate` (e.g., `Storefront burn rate`)."
  - "Create two **Instant** VictoriaMetrics queries in **Code** mode: Query A computes `(5xx_rate / total_rate) / 0.01` over `[1h]` for `service_name=\"storefront\"`, and Query B runs the exact same expression over `[5m]`."
  - "Delete Grafana's default *Reduce* and *Threshold* expressions, add a **Math** expression `$A > 14.4 && $B > 14.4`, set it as the alert condition, assign a folder/evaluation group, and click **Save rule and exit** before checking."
---

Single-window threshold alerts are why on-call rotations burn out. Alert on `"5xx > 10/min"` and it pages every afternoon peak while missing a 50% outage at 3 a.m. Alert on `"error ratio > 1% for 5 minutes"` and a harmless 2-minute deploy blip wakes someone up. Alert over a 1-hour window alone and the alert keeps firing for 55 minutes *after* you rolled back and fixed the site.

**Multi-window burn-rate alerts** fix all three problems. Instead of alerting on raw error counts or CPU, you alert on **how fast the error budget is being consumed**:

```text
burn rate = observed error ratio / allowed error ratio        # allowed = 1 - SLO (0.01 for 99%)
```

- **Burn rate = `1`:** you spend 100% of your 30-day budget in exactly 30 days.
- **Burn rate = `14.4`:** you burn **2% of a 30-day budget in just 1 hour** (exhausting the entire month in `30 / 14.4 ≈ 2.1` days). At a 99% SLO, that means **14.4% of requests are failing**—definitely worth a 3 a.m. page.

## Why two windows beat one

```text
  Outage starts                 Fix deployed
       │                             │
  [1h] ░░░░██████████████████████████████████████  (high precision: confirms real budget loss, slow to clear)
  [5m] ░░░░██████████████████████████░░░░░░░░░░░░  (fast reset: clears minutes after the fix lands)
  AND  ░░░░██████████████████████████░░░░░░░░░░░░  ──> Pages fast on real outages, stops immediately on recovery
```

Requiring **both** the long window (`[1h]`) and the short window (`[5m]`) to exceed `14.4` means brief spikes don't page, real outages do, and the alert resolves within minutes of recovery.

| Severity | Burn rate | Long / short window | Budget consumed in long window | Routing |
| --- | --- | --- | --- | --- |
| Fast burn | **14.4×** | `1h` and `5m` | 2% of 30d budget | **Page immediately** |
| Medium burn | **6×** | `6h` and `30m` | 5% of 30d budget | **Page** |
| Slow burn | **1×** | `3d` and `6h` | 10% of 30d budget | **Ticket (business hours)** |

> [!WARNING]
> **Two classic Grafana alerting traps:**
> 1. **Leaving the default *Reduce* and *Threshold* expressions attached.** When both queries are set to **Instant**, delete those default expressions and replace them with a single **Math** expression (`$A > 14.4 && $B > 14.4`) marked as the alert condition.
> 2. **Forgetting to save.** Previewing a rule does not persist it—the check only sees the rule after you click **Save rule and exit**.

## Try it: build the fast-burn rule in Grafana

Open **Grafana → Alerting → Alert rules → New alert rule** and configure:

1. **Rule name:** `Storefront burn rate` (must include `burn rate`).
2. **Query A** (data source *VictoriaMetrics*, **Code** mode, type **Instant**) — 1-hour burn rate for a 99% SLO (`0.01` budget):
   ```promql
   (
     sum(rate(http_server_request_duration_seconds_count{service_name="storefront", http_response_status_code=~"5.."}[1h]))
     /
     sum(rate(http_server_request_duration_seconds_count{service_name="storefront"}[1h]))
   ) / 0.01
   ```
3. **Query B** (**Add query**, **Code** mode, type **Instant**): the exact same expression with `[5m]` in both places.
4. **Condition:** Delete the default *Reduce* and *Threshold* expressions, add a **Math** expression `$A > 14.4 && $B > 14.4`, and set it as the alert condition.
5. **Folder & evaluation:** Choose the *Signal Lab* folder, pick or create an evaluation group (e.g., `slo`, every `1m`), set pending period to `2m`, and click **Save rule and exit**.

**What to look for:** Press **Preview** before saving (or check the queries in Explore). Under normal Signal Shop traffic (~1–2% errors), both `$A` and `$B` sit around `1`–`2` so the alert stays green (`Normal`). If errors are injected into checkout or storefront, `$B` (`[5m]`) climbs first, followed by `$A` (`[1h]`). Once saved, click **Check** here.

