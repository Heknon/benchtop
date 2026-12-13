---
title: Upload errors after an upgrade
summary: About one upload in ten fails with "please try again", only under load, since the client library upgrade.
kind: incident
minutes: 15
concepts: [retries-backoff]
assumes: [Retrying 503 SlowDown]
tools: [victoriametrics:dashboards, victoriametrics:explore]
console:
  examples:
  - list-objects-v2 --bucket docshare-docs --prefix tmp/ --max-keys 5
  - bucket-stats --bucket docshare-docs
incident:
  duration_s: 900
  timeline:
  - at: 0
    load: 2
  - at: {min: 150, max: 420}
    fault: true
    set:
      uploads: {retries: 1, slowdown: 0.12}
    load: 4
hints:
- What status code do the failing uploads get?
- Does the gateway refuse other services' requests too? What does the 503's error code say?
- A client that retries sends the same operation again. Count PutObject requests against successful uploads.
quiz:
  questions:
  - id: start
    kind: time
    prompt: When did the upload errors start? (to the minute)
    tolerance_s: 120
    hint: Look at `docshare_operations_total` for failed uploads or non-2xx responses from `uploads`.
  - id: cause
    prompt: Why do the uploads fail?
    options:
    - {id: noretry, label: "The gateway answers some requests with 503 SlowDown, and the upgraded `uploads` client no longer retries them"}
    - {id: network, label: "The network drops connections under load and the uploads time out"}
    - {id: quota, label: "The bucket hit its quota, so some writes are refused until space frees up"}
    - {id: bug, label: "The new library corrupts the request signature when many requests run at once"}
    answer: noretry
    explanation: >-
      A 503 with code `SlowDown` (or `ServiceUnavailable`) is the store asking
      the client to back off and try again. The gateway always shed a few
      requests at peaks, and the old client retried them, so nobody saw it.
      The upgrade configured `total_max_attempts: 1`, which means every 503
      reaches the user.
  - id: mechanism
    prompt: What should the client do with a 503 SlowDown?
    options:
    - {id: backoff, label: "Retry the same request a few times with exponential backoff and jitter, then give up"}
    - {id: immediate, label: "Retry immediately in a tight loop until it succeeds"}
    - {id: fail, label: "Fail at once: a 5xx means the store is broken"}
    - {id: switch, label: "Switch to multipart uploads, which aren't throttled"}
    answer: backoff
    explanation: >-
      botocore's `standard` retry mode does exactly that: it retries throttling
      and 5xx errors with exponential backoff and jitter. Retrying at once makes
      the overload worse, and every client doing it at the same moment is how
      a brief peak turns into an outage.
  - id: evidence
    kind: query
    backend: victoriametrics
    language: metricsql
    prompt: Write a query that shows 503 responses per second, one series per service.
    must_include: [s3tap_requests_total, "503"]
    must_match:
    - {pattern: "rate\\(|increase\\(", message: "`s3tap_requests_total` is a counter that only goes up; take a `rate` over a window to see requests per second."}
    mistakes:
    - pattern: 'increase\s*\('
      message: "`increase()` counts 503s over the whole window. The question asks for responses per second: use `rate()`."
    expect:
      value: {gte: 0.9}
      top: {service: uploads}
    hint: "Filter `s3tap_requests_total` on `code`, take a `rate` and sum it by service."
    placeholder: sum by (service) (rate(s3tap_requests_total{...}[1m]))
    explanation: A busy store always sheds a few requests with 503 and a retrying client absorbs them. Here `uploads` gets several times its usual share, and nothing tries them again.
sources:
- "scenarios/docshare/app.py"
- "metric:s3tap_requests_total"
- "docs/evidence/throttling.out"
- "target/botocore/config.py#Config"
---

**#support, 11:30**: *"About one upload in ten fails with 'please try again'.
It started after the client library upgrade, but only under load. The network
team says the links are fine."*

The uploads team suspects a bug in the new library and wants to roll back
immediately. Rolling back might quiet the alerts, but nobody would know what
broke. Find out what the store is returning and how the client handles it.

## How to investigate

- **What do the failing requests get back?** The *docshare on S3* dashboard
  breaks responses down by service and status code. In **Explore**,
  `s3tap_requests_total` has `service`, `op`, and `code` labels.
- **What does the application report?** `docshare_operations_total` counts
  uploads per service and `result` (`ok` or `error`).
- **Compare store traffic with app outcomes.** Look at how `PutObject` counts
  line up with successful and failed uploads.

## Your job

1. Press **Start incident**. docshare runs normally for a few minutes before
   load rises and the fault triggers. The incident runs for 15 minutes.
2. Find **when** the errors started, **why** uploads fail, and **what** the
   client should do.
3. Prove it with a MetricsQL query in **Explore**.

> [!TIP]
> Check both what the store answers and how the client reacts to it.
