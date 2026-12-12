---
title: Failure rate with ES|QL
summary: Turn event.outcome into a failure rate per service with EVAL and CASE.
kind: query
minutes: 7
concepts: [event.outcome, EVAL, CASE, ratio]
assumes: [ES|QL FROM, WHERE and STATS]
sources:
  - "backends/elastic/plugin.yaml"
  - "backends/elastic/collector.yaml"
query:
  backend: elastic
  language: esql
  range_s: 900
  examples:
    - {label: Outcomes per service, query: "FROM traces-apm* | WHERE processor.event == \"transaction\" AND @timestamp > NOW() - 15 minutes | STATS n = COUNT(*) BY service.name, event.outcome"}
    - {label: Failed transactions by status code, query: "FROM traces-apm* | WHERE processor.event == \"transaction\" AND event.outcome == \"failure\" | STATS n = COUNT(*) BY service.name, http.response.status_code"}
checks:
  - id: shape
    type: query
    title: "Compute a `failure_rate` column from `event.outcome`, per service"
    must_include: ["event.outcome", "failure", "STATS", "service.name"]
    expect: {rows: {min: 2}, columns: [failure_rate, service.name]}
    success: A failure rate per service.
  - id: answer
    type: query
    title: Failure rate (0 to 1) per service, last 15 minutes
    reference: 'FROM traces-apm* | WHERE processor.event == "transaction" AND @timestamp > NOW() - 15 minutes | EVAL failed = CASE(event.outcome == "failure", 1, 0) | STATS failure_rate = AVG(failed) BY service.name'
    value_columns: [failure_rate]
    tolerance: 0.1
    hint: "Turn each transaction into 1 (failed) or 0 (not) with `EVAL failed = CASE(event.outcome == \"failure\", 1, 0)`; the average of that column is the failure rate. Keep only the `failure_rate` and `service.name` columns."
    success: "checkout and storefront fail a little (their 502s after card declines); payments shows 0: a 402 decline isn't a server failure."
hints:
  - "To compute a rate in one `STATS` step, first map each transaction to `1` (failed) or `0` (not failed) using `EVAL` and `CASE(condition, 1, 0)`."
  - "Check `event.outcome == \"failure\"` inside `CASE(...)` after filtering to `processor.event == \"transaction\"` and `@timestamp > NOW() - 15 minutes`."
  - "Aggregate with `STATS failure_rate = AVG(failed) BY service.name`—the average of 0s and 1s is the failure ratio, and returns only `failure_rate` and `service.name`."
---

Raw error counts are meaningless without traffic volume. Fifty failures out of 100 requests is a major outage; fifty failures out of 500,000 is 0.01% background noise. To measure reliability properly in ES|QL, you turn `event.outcome` into a **ratio per service**.

## How Elastic classifies transaction outcomes

APM Server stamps every transaction and span with `event.outcome`:

| `event.outcome` | Meaning for an HTTP transaction |
| --- | --- |
| `success` | Handled normally—including **4xx** client responses like `402` or `404` |
| `failure` | HTTP **5xx** response, or an explicit span status of `ERROR` |
| `unknown` | Not enough metadata to classify |

## Computing a ratio with `EVAL` + `CASE`

You can compute a proportion in a single pass by turning a boolean condition into `1` or `0` and taking its average:

```text
transaction row      EVAL flag = CASE(...)      STATS rate = AVG(flag)
  ok             ──►   0                     ──┐
  ok             ──►   0                     ──┼──► (0 + 0 + 1 + 0) / 4 = 0.25
  matched        ──►   1                     ──┤
  ok             ──►   0                     ──┘
```

The average of a column of `0`s and `1`s is mathematically identical to `matched / total`. Here is a parallel example that computes the **slow-request rate** (share of transactions slower than 100 ms) per endpoint on `storefront`:

```esql
FROM traces-apm*
| WHERE processor.event == "transaction"
    AND service.name == "storefront"
    AND @timestamp > NOW() - 15 minutes
| EVAL is_slow = CASE(transaction.duration.us > 100000, 1, 0)
| STATS slow_rate = AVG(is_slow) BY transaction.name
| SORT slow_rate DESC
```

> [!TIP]
> Need the raw counts alongside the ratio? Aggregate both and cast the denominator to a float:
> `STATS total = COUNT(*), failed = SUM(failed) BY service.name | EVAL failure_rate = failed / TO_DOUBLE(total)`.
> Without `TO_DOUBLE`, integer division (`failed / total`) rounds every rate below 100% down to `0`.

> [!WARNING]
> Make sure your final table contains only `failure_rate` and `service.name` (use `KEEP` if you computed intermediate columns), and keep both `processor.event == "transaction"` and `@timestamp > NOW() - 15 minutes` in `WHERE`.

## Try it

Write an ES|QL query that returns a `failure_rate` between `0` and `1` for **each service** over the **last 15 minutes** of transactions, returning only `failure_rate` and `service.name`.

**What to look for:**
- `checkout` and `storefront` show a small non-zero failure rate (their HTTP `502` responses when a card is declined).
- `payments` shows `0` even though card declines happen there: a declined card returns HTTP `402`, which Elastic counts as a client response (`success`), not a server failure.

