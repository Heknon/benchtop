---
title: Thumbnails stopped
summary: Previews stopped appearing for new documents. Three changes went out this morning. Which one was it?
kind: incident
minutes: 15
concepts: [bucket-policy, policy-evaluation, error-codes]
assumes: [When a Deny wins]
tools: [victoriametrics:dashboards, victoriametrics:explore]
console:
  examples:
  - bucket-stats --bucket docshare-docs
  - get-bucket-policy --bucket docshare-docs
  - get-bucket-lifecycle-configuration --bucket docshare-docs
  - list-objects-v2 --bucket docshare-docs --prefix previews/fernwood/ --max-keys 5
  - list-objects-v2 --bucket docshare-docs --prefix docs/fernwood/ --max-keys 5
incident:
  duration_s: 900
  timeline:
  - at: 0
    load: 2
  - at: {min: 150, max: 420}
    fault: true
    set:
      retention: {policy_deny: true}
hints:
- Is the thumbnailer slow, or are its requests failing? Check its HTTP status codes.
- A 403 means the store refused the request. Check what governs access to `docshare-docs`.
- Read the bucket policy carefully and check which statements match the thumbnailer's `GetObject` calls.
quiz:
  questions:
  - id: start
    kind: time
    prompt: When did the thumbnailer start failing? (to the minute)
    tolerance_s: 120
    hint: Look at the thumbnailer's requests by status code.
  - id: cause
    prompt: Which of the morning's changes stopped the previews?
    options:
    - {id: policy, label: "The bucket policy update on `docshare-docs`"}
    - {id: links, label: "The links deploy, which changed how presigned URLs are signed"}
    - {id: reports, label: "The reports deploy, which now reads every tenant's documents"}
    - {id: load, label: "None of them: the uploads outgrew the thumbnailer, whose three workers can't keep up any more"}
    answer: policy
    explanation: >-
      The policy gained `QuarantineUnscannedDocuments`, a Deny on
      `s3:GetObject` for `docs/*`. It names the thumbnailer (and reports, which
      never reads objects, so nothing shows there). Every `GetObject` the
      thumbnailer sends now answers 403.
  - id: mechanism
    prompt: The policy still has the `ThumbnailerRead` Allow for `docs/*`. Why is the thumbnailer refused?
    options:
    - {id: deny, label: "An explicit Deny that matches the request beats any Allow, wherever it appears in the policy"}
    - {id: order, label: "Statements are evaluated in order and the Deny comes last"}
    - {id: specific, label: "The more specific resource wins"}
    - {id: owner, label: "Only the bucket owner may read objects once a policy has a Deny"}
    answer: deny
    explanation: >-
      Policy evaluation collects every statement that matches the request. One
      matching Deny decides the outcome; the order of statements and how
      specific their resources are don't matter. The Deny was meant for
      `docs/private/*`, and its resource is `docs/*`. The thumbnailer queues the
      document again after each 403, so its backlog grows and it looks slow.
  - id: evidence
    kind: query
    backend: victoriametrics
    language: metricsql
    prompt: Write a query that shows 403 responses per second, one series per service.
    must_include: [s3tap_requests_total, "403"]
    must_match:
    - {pattern: "rate\\(|increase\\(", message: "`s3tap_requests_total` is a counter that only goes up; take a `rate` over a window to see requests per second."}
    expect:
      value: {gt: 0}
      top: {service: thumbnailer}
    hint: "`s3tap_requests_total` has a `code` label. Sum the rate of 403s by service."
    placeholder: sum by (service) (rate(s3tap_requests_total{...}[1m]))
    explanation: The thumbnailer is denied, and keeps retrying the same documents.
sources:
- "scenarios/docshare/app.py"
- "metric:s3tap_requests_total"
- "docs/evidence/policy_conditions.out"
---

**#product, 13:05**: *"Previews stopped appearing for new documents around
lunchtime. Three changes went out this morning: a links deploy, a reports deploy
and a bucket policy update."*

The thumbnailer team sees their backlog climbing and is about to add more
workers. Before they scale up, find out whether the thumbnailer is actually
slow or whether something is stopping it.

## How to investigate

- **What is the thumbnailer getting back?** The *docshare on S3* dashboard
  breaks requests down by service and status code. In **Explore**,
  `s3tap_requests_total{service="thumbnailer"}` has `op` and `code` labels.
- **How is the queue behaving?** `docshare_thumbnail_backlog` tracks documents
  waiting for a preview.
- **What does the bucket look like?** Use the console to inspect bucket
  settings, policies, and recent objects under `docs/` and `previews/`.

## Your job

1. Press **Start incident**. docshare runs normally for a few minutes before
   the fault triggers. The incident runs for 15 minutes.
2. Find **when** previews stopped, **which** change caused it, and **why** the
   thumbnailer is being blocked.
3. Prove it with a MetricsQL query in **Explore**.

> [!TIP]
> Adding more workers will not help if every worker's requests are being
> rejected.
