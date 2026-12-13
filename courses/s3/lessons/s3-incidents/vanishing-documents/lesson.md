---
title: Documents that vanish
summary: Download links to older documents return 404. New uploads work. Did the link expiry change?
kind: incident
minutes: 15
concepts: [lifecycle-rules, lifecycle-versioned, presigned-urls]
assumes: [Your first lifecycle rule, Presigned downloads]
tools: [victoriametrics:dashboards, victoriametrics:explore]
console:
  examples:
  - bucket-stats --bucket docshare-docs
  - list-objects-v2 --bucket docshare-docs --prefix docs/fernwood/ --max-keys 5
  - get-bucket-lifecycle-configuration --bucket docshare-docs
  - get-bucket-policy --bucket docshare-docs
  - get-bucket-versioning --bucket docshare-docs
incident:
  duration_s: 900
  timeline:
  - at: 0
    load: 2
  - at: {min: 150, max: 420}
    fault: true
    set:
      retention: {lifecycle_everything: true, days: 2}
hints:
- Compare what an expired presigned URL returns versus what `links` is getting back now.
- Watch `s3_bucket_objects` for `docshare-docs` across the whole incident, not just at one moment.
- Inspect the bucket's configuration (lifecycle, policy, versioning) to see what could remove objects automatically.
quiz:
  questions:
  - id: start
    kind: time
    prompt: When did documents start to disappear? (to the minute)
    tolerance_s: 120
    hint: Look at `s3_bucket_objects` for `docshare-docs`, or at 404s from `links`.
  - id: cause
    prompt: What is deleting the documents?
    options:
    - {id: lifecycle, label: "A lifecycle rule on `docshare-docs` whose filter matches every key"}
    - {id: retention, label: "The retention job's 20-minute delete loop, which started deleting too early"}
    - {id: expiry, label: "The presigned URLs expire sooner, so the documents look missing"}
    - {id: thumbnailer, label: "The thumbnailer overwrites documents with their previews"}
    answer: lifecycle
    explanation: >-
      The rule `expire-scratch` was meant for `tmp/` manifests. Its filter now
      has an empty prefix, which matches every key in the bucket, so the
      gateway's lifecycle worker expires every document two lifecycle days
      after it was written, archive included.
  - id: mechanism
    prompt: Why do the download links answer 404 and not 403?
    options:
    - {id: gone, label: "The URLs are still valid: the signature checks out, the object is gone, and `links` may list the bucket, so the gateway says `NoSuchKey`"}
    - {id: expired, label: "The URLs expired, and this gateway reports an expired signature as 404 instead of 403"}
    - {id: policy, label: "A new bucket policy hides the documents from `links`, and hidden objects answer 404"}
    - {id: versioning, label: "Lifecycle added delete markers, and only a GET with a version id can read past them"}
    answer: gone
    explanation: >-
      An expired presigned URL fails with 403 `AccessDenied` ("Request has
      expired"). These URLs are fine: the request is authenticated and
      authorized, and the key doesn't exist. Because `links` has
      `s3:ListBucket`, the gateway may say so: 404 `NoSuchKey`. Without
      ListBucket the same missing object answers 403. The bucket isn't
      versioned, so expiration deletes the objects for good.
  - id: evidence
    kind: query
    backend: victoriametrics
    language: metricsql
    prompt: Write a query that shows 404 responses per second, one series per service.
    must_include: [s3tap_requests_total, "404"]
    must_match:
    - {pattern: "rate\\(|increase\\(", message: "`s3tap_requests_total` is a counter that only goes up; take a `rate` over a window to see requests per second."}
    expect:
      value: {gt: 0}
      top: {service: links}
    hint: "`s3tap_requests_total` has `service`, `op` and `code` labels. Take a `rate` and sum it by service."
    placeholder: sum by (service) (rate(s3tap_requests_total{...}[1m]))
    explanation: Only `links` gets 404s. Its URLs are valid, but the documents they point to have been expired.
sources:
- "scenarios/docshare/app.py"
- "metric:s3tap_requests_total"
- "metric:s3_bucket_objects"
- "target/botocore/data/s3/service-2.json#LifecycleRuleFilter"
---

**#support, 10:12**: *"Customers say download links to older documents give
'NoSuchKey'. New uploads download fine. Did someone shorten the link expiry?"*

The links team says they have not deployed anything this week. Before assuming
presigned URLs are expiring early, check what status codes `links` is seeing
and what is happening to the bucket itself.

## How to investigate

- **What do the failing requests look like?** The *docshare on S3* dashboard
  splits requests by service and status code. In **Explore**, you can query
  `s3tap_requests_total` directly.
- **Are the documents still there?** `s3_bucket_objects{bucket="docshare-docs"}`
  tracks current object count over time, and `list-objects-v2` / `bucket-stats`
  in the console show the bucket's live state.
- **What changed on the bucket?** Use the console to inspect the bucket's
  lifecycle configuration, policy, and versioning.

## Your job

1. Press **Start incident**. docshare runs normally for a few minutes before
   the fault triggers. The incident runs for 15 minutes.
2. Find **when** documents started to disappear, **what** is removing them, and
   **why** the links answer 404.
3. Prove it with a MetricsQL query in **Explore**.

> [!TIP]
> Distinguish an authentication/expiry failure from a missing object before
> blaming the signing service.
