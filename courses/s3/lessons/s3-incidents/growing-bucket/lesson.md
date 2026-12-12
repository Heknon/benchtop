---
title: A bucket that keeps growing
summary: The state bucket grows by thousands of objects an hour, but the app keeps one small file per tenant.
kind: incident
minutes: 15
concepts: [noncurrent-cost, versioning]
assumes: [What old versions cost]
tools: [victoriametrics:dashboards, victoriametrics:explore]
console:
  examples:
  - bucket-stats --bucket docshare-state
  - list-objects-v2 --bucket docshare-state
  - list-object-versions --bucket docshare-state --prefix index/fernwood --max-keys 5
  - list-multipart-uploads --bucket docshare-state
  - get-bucket-versioning --bucket docshare-state
  - get-bucket-lifecycle-configuration --bucket docshare-state
incident:
  duration_s: 900
  timeline:
  - at: 0
    load: 2
  - at: {min: 150, max: 420}
    fault: true
    set:
      retention: {versioned_rewrites: true}
hints:
- A listing of `docshare-state` shows six objects. What else can accumulate in a bucket without showing up in `ListObjectsV2`?
- Check how frequently `uploads` overwrites each tenant's index file in `docshare-state`.
- Inspect `docshare-state`'s bucket configuration (versioning and lifecycle) in the console.
quiz:
  questions:
  - id: start
    kind: time
    prompt: When did the bucket start to grow? (to the minute)
    tolerance_s: 120
    hint: Look at the bucket metrics for `docshare-state` on the dashboard to see when total stored entries diverged from `s3_bucket_objects`.
  - id: cause
    prompt: What is accumulating in `docshare-state`?
    options:
    - {id: noncurrent, label: "Noncurrent versions of the six index files: versioning was turned on and every rewrite keeps the old copy"}
    - {id: markers, label: "Delete markers that the retention job leaves each time it removes an old document"}
    - {id: tmp, label: "Upload manifests that `uploads` now writes to `docshare-state` instead of `tmp/`"}
    - {id: parts, label: "Parts of multipart uploads of the index files that never completed"}
    answer: noncurrent
    explanation: >-
      `uploads` rewrites `index/<tenant>.json` after every upload, about twice
      a second in total. On an unversioned bucket each PUT replaces the object.
      Once versioning is enabled, each PUT adds a version and the previous one
      becomes noncurrent: stored, billed and invisible to `ListObjectsV2`.
  - id: mechanism
    prompt: What stops the growth without losing the protection versioning gives?
    options:
    - {id: rule, label: "A lifecycle rule with `NoncurrentVersionExpiration` (and `NewerNoncurrentVersions` to keep a few), so old versions are removed after a set time"}
    - {id: suspend, label: "Suspend versioning on the bucket: that stops new versions and deletes the noncurrent ones"}
    - {id: delete, label: "Delete the six index files once: that removes their versions, and `uploads` writes fresh ones"}
    - {id: expire, label: "A lifecycle rule with `Expiration: Days`, which removes old versions once they reach that age"}
    answer: rule
    explanation: >-
      Suspending versioning stops new versions but keeps every existing one.
      Deleting a key in a versioned bucket adds a delete marker and keeps all
      versions. `Expiration` acts on current versions. Only
      `NoncurrentVersionExpiration` removes noncurrent versions, after a number
      of days, optionally keeping the newest few.
  - id: evidence
    kind: query
    backend: victoriametrics
    language: metricsql
    prompt: Write a query that shows, per bucket, how many stored versions are not current objects.
    must_include: [s3_bucket_versions, s3_bucket_objects]
    expect:
      value: {gte: 100, lte: 100000}
      top: {bucket: docshare-state}
    hint: "`s3_bucket_versions` counts every stored version; `s3_bucket_objects` counts current ones. Both have a `bucket` label."
    placeholder: s3_bucket_versions - ...
    explanation: The difference keeps climbing in `docshare-state` while its object count stays at six.
sources:
- "scenarios/docshare/app.py"
- "metric:s3_bucket_versions"
- "metric:s3_bucket_objects"
- "target/botocore/data/s3/service-2.json#NoncurrentVersionExpiration"
---

**#platform, 16:20**: *"The `docshare-state` bucket grows by thousands of objects
an hour, but the app only keeps one small file per tenant. A listing shows six
files. What's going on?"*

The app team insists they only ever write six keys, and `ListObjectsV2` agrees
with them. The storage metrics tell a different story—and both are right.

## How to investigate

- **What is growing?** Check the *docshare on S3* dashboard for
  `docshare-state`'s object and storage metrics over time.
- **Who writes to the bucket, and how often?** Inspect `s3tap_requests_total`
  broken down by `service` and `op`.
- **What does the bucket hold?** Use the console (`bucket-stats`, listings, and
  bucket settings) to see what `ListObjectsV2` is not showing.

## Your job

1. Press **Start incident**. docshare runs normally for a few minutes before
   the fault triggers. The incident runs for 15 minutes.
2. Find **when** the growth started, **what** is accumulating, and **what**
   stops it cleanly.
3. Prove it with a MetricsQL query in **Explore**.

> [!TIP]
> When `ListObjectsV2` and bucket storage stats disagree, inspect everything
> the bucket holds—not just current keys.
