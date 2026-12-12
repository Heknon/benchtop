---
title: Reports getting slower
summary: The tenant report used to take seconds and now takes much longer. Nothing changed in the report job, they say.
kind: incident
minutes: 15
concepts: [listing-at-scale, list-pagination, bucket-index]
assumes: [Finding objects without listing]
tools: [victoriametrics:dashboards, victoriametrics:explore]
console:
  examples:
  - list-objects-v2 --bucket docshare-docs --prefix docs/fernwood/ --max-keys 5
  - list-objects-v2 --bucket docshare-docs --delimiter /
  - bucket-stats --bucket docshare-docs
incident:
  duration_s: 900
  timeline:
  - at: 0
    load: 2
  - at: {min: 150, max: 420}
    fault: true
    set:
      reports: {list_everything: true}
hints:
- Is each listing request slower, or are there more of them?
- How many keys does one tenant have? How many does the whole bucket have?
- A listing returns at most 1,000 keys a page. What decides how many pages a tenant's report needs?
quiz:
  questions:
  - id: start
    kind: time
    prompt: When did the reports get slower? (to the minute)
    tolerance_s: 120
    hint: Look at `docshare_report_seconds` or the request rate from `reports`.
  - id: cause
    prompt: What makes the reports slower?
    options:
    - {id: prefix, label: "The report lists without the tenant's prefix, so each tenant's pass pages through every key in the bucket"}
    - {id: store, label: "Each listing request got slower because the gateway is overloaded"}
    - {id: growth, label: "The bucket grew tenfold this week"}
    - {id: throttle, label: "The gateway throttles `reports` with 503 SlowDown"}
    answer: prefix
    explanation: >-
      With `Prefix=docs/<tenant>/` one page covers a tenant. Without it the
      report reads the whole bucket (archive, previews and `tmp/` included) and
      throws away the keys of other tenants, once per tenant. The number of
      requests went up about tenfold; the time of each request barely moved.
  - id: mechanism
    prompt: Why does the cost depend on the prefix and not on the total size of the bucket?
    options:
    - {id: sorted, label: "Keys are kept sorted in the bucket index, so a prefix listing seeks to the first matching key and stops after the last one"}
    - {id: folders, label: "The store keeps a folder per tenant and a prefix listing opens only that folder"}
    - {id: cache, label: "The gateway caches listings per prefix"}
    - {id: parallel, label: "Prefix listings run in parallel on several index shards and finish sooner"}
    answer: sorted
    explanation: >-
      There are no folders. The index is a sorted map of keys, so a listing
      with a prefix starts at that prefix and reads only matching keys, 1,000 a
      page. A listing without one has to read every key. The cost of a listing
      follows how many keys match, so put what you list by first in the key.
  - id: evidence
    kind: query
    backend: victoriametrics
    language: metricsql
    prompt: Write a query that shows `ListObjectsV2` requests per second, one series per service.
    must_include: [s3tap_requests_total, ListObjectsV2]
    must_match:
    - {pattern: "rate\\(|increase\\(", message: "`s3tap_requests_total` is a counter that only goes up; take a `rate` over a window to see requests per second."}
    expect:
      value: {gte: 0.8}
      top: {service: reports}
    hint: "The tap's `op` label names the S3 operation. Sum the rate by service."
    placeholder: sum by (service) (rate(s3tap_requests_total{...}[2m]))
    explanation: "`reports` now sends about ten times as many listing requests as before."
sources:
- "scenarios/docshare/app.py"
- "metric:s3tap_requests_total"
- "metric:s3tap_request_seconds"
- "docs/evidence/listing.out"
---

**#data, 08:55**: *"The tenant report used to finish in a couple of seconds.
Now it takes a lot longer, and it's getting worse. Nothing changed in the report
job. Is the storage slow?"*

The report job's team points at the store. The store team points at the bucket,
which has grown. Before anyone asks for faster hardware, find out what the report
actually sends.

## How to investigate

- **How long does a request take, and how many are there?** The *docshare on
  S3* dashboard has request rates and latency per service.
  `s3tap_request_seconds` is a histogram per service and operation; 
  `s3tap_requests_total` counts requests. `docshare_report_seconds` and
  `docshare_report_listing_requests` describe the last report.
- **How big is the bucket, and how big is one tenant?** In the console,
  `bucket-stats` counts the keys, and `list-objects-v2 --prefix docs/fernwood/`
  shows one tenant.

## Your job

1. Press **Start incident**. docshare runs normally for a few minutes. The
   incident runs for 15 minutes.
2. Find **when** the reports got slower, **what** changed in what they send and
   **why** that matters.
3. Prove it with a MetricsQL query in **Explore**.

> [!TIP]
> Time per request and number of requests are two different problems. Check
> both before blaming the store.
