---
title: Error ratio per service
summary: Divide 5xx responses by all responses to get each service's error ratio.
kind: query
minutes: 7
concepts: [ratio, vector matching, status code regex]
assumes: [rate() on counters, sum by]
sources:
  - "scenarios/shop/app.py:238"
  - "target/opentelemetry-python-contrib/instrumentation/opentelemetry-instrumentation-fastapi/src/opentelemetry/instrumentation/fastapi/__init__.py#FastAPIInstrumentor"
  - "target/opentelemetry-python/opentelemetry-semantic-conventions/src/opentelemetry/semconv/metrics/http_metrics.py#HTTP_SERVER_REQUEST_DURATION"
  - "backends/victoriametrics/plugin.yaml"
  - "backends/victoriametrics/collector.yaml"
query:
  backend: victoriametrics
  language: metricsql
  range_s: 900
  examples:
  - {label: Responses by status code, query: 'sum by (service_name, http_response_status_code) (rate(http_server_request_duration_seconds_count[5m]))'}
  - {label: Checkout failure ratio (business view), query: 'sum(rate(shop_checkouts_total{outcome="failed"}[5m])) / sum(rate(shop_checkouts_total[5m]))'}
checks:
- id: shape
  type: query
  title: Divide a 5xx rate by a total rate
  must_include: [/, http_response_status_code]
  expect:
    rows: {min: 1}
    columns: [service_name, value]
  success: Ratio of two rates, matched by service.
  mistakes:
  - {pattern: 'status_code\s*=~?\s*"(2\.\.|[23]\d\d|\(2)', message: 'Divide the errors by all requests, not only the successful
      ones: errors / (errors + successes) is the error ratio.'}
  must_match:
  - {pattern: \b(rate|increase)\(, message: 'Use `rate(...[5m])` (or `increase`) so both sides cover the same recent window.'}
  - {pattern: '\[\s*5m\s*\]', message: 'The question is about the last 5 minutes: use a `[5m]` window on both sides.'}
- id: answer
  type: query
  title: 5xx error ratio for each service
  reference: sum by (service_name) (rate(http_server_request_duration_seconds_count{http_response_status_code=~"5.."}[5m]))
    / sum by (service_name) (rate(http_server_request_duration_seconds_count[5m]))
  tolerance: 0.05
  hint: Count only 5xx in the numerator (`=~"5.."`), everything in the denominator, and use `sum by (service_name)` on both
    sides so the labels match.
  success: 'About 2% for checkout and half that for storefront, which also serves /api/products. payments isn''t here at all:
    its card declines are 402s.'
  alternatives: ['sum by (service_name) (increase(http_server_request_duration_seconds_count{http_response_status_code=~"5.."}[5m]))
      / sum by (service_name) (increase(http_server_request_duration_seconds_count[5m]))']
hints:
  - 'Binary `/` only pairs series that have identical label sets. Aggregate *both* numerator and denominator with `sum by (service_name)`.'
  - 'Filter the numerator to server errors using `http_response_status_code=~"5.."` (card declines are 402s, not server errors). Leave the denominator unfiltered so it counts *all* requests.'
  - 'Use the same `rate(...[5m])` wrapper on both sides of `/`: 5xx rate per service divided by total request rate per service.'
---

Raw error counts don't scale. Ten errors per minute is an outage when you serve 20 requests per minute, and background noise when you serve 20,000. Dividing errors by total requests produces a **ratio** between `0` and `1` that means the exact same thing at 3 AM and during peak traffic — and maps directly to SLO error budgets.

## How `/` matches series by labels

Binary operators like `/` don't blindly divide numbers — they pair each series on the left with the series on the right that has the **exact same label set**.

Here is how a **checkout failure ratio per user tier** pairs up:

```text
Numerator:   sum by (app_user_tier) (rate(shop_checkouts_total{outcome="failed"}[5m]))
               {app_user_tier="gold"}      -> 0.02/s
               {app_user_tier="standard"}  -> 0.05/s
                         ÷   (pairs identical label sets)
Denominator: sum by (app_user_tier) (rate(shop_checkouts_total[5m]))
               {app_user_tier="gold"}      -> 0.42/s   ==>  0.048 (4.8%)
               {app_user_tier="standard"}  -> 1.15/s   ==>  0.043 (4.3%)
```

Notice why `sum by (...)` on **both** sides is mandatory. If you divide raw `rate(...)` series without aggregating, the numerator carries `http_response_status_code="500"` while the denominator carries `"200"`, `"402"`, and `"500"`. The label sets don't match, so `/` either returns empty results or divides `500`s by `500`s (giving `1.0`!).

A label set that exists only in the denominator (zero errors in the window) has no partner on the left and simply drops out of the result.

> [!TIP]
> Want zero-error services to appear as `0` instead of disappearing? Fill the numerator from the denominator: `(errors or total * 0) / total`. For this lesson's check, leave them out.

## Which errors belong in the numerator?

Not every non-2xx response is a server failure. `payments` returns **HTTP 402** whenever the simulated card issuer declines a card — the payment service did its job correctly. Server-side failures are **5xx** status codes, selected cleanly with the regex matcher `http_response_status_code=~"5.."`.

## Common traps

- **Dividing by 2xx instead of all requests.** `errors / successes` is an odds ratio, not an error ratio — if every request fails, it divides by zero instead of returning `1.0`. Never put a status-code filter on the denominator.
- **Mismatched windows.** Using `[5m]` in the numerator and `[1m]` in the denominator compares two different time slices and can even produce ratios greater than `1.0` during traffic drops.

> [!WARNING]
> Always divide errors by **all** requests (`errors / total`), not `errors / 2xx`.

## Try it

Return the **5xx error ratio per service** over the last 5 minutes, as a decimal between `0` and `1`.

### What to look for

You should see small decimals around `0.01`–`0.02` (1–2%) for `checkout` and `storefront`. Notice that `payments` does not appear at all — its declines are `402`s, not `5xx`s.
