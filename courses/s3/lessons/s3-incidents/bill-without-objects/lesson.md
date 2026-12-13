---
title: Storage up, objects flat
summary: The docs bucket's storage keeps climbing while the document count barely moves. Is the thumbnailer writing huge previews?
kind: incident
minutes: 15
concepts: [incomplete-multipart, abort-mpu-rule, cost-model]
assumes: [Uploads nobody finished]
tools: [victoriametrics:dashboards, victoriametrics:explore]
console:
  examples:
  - bucket-stats --bucket docshare-docs
  - list-objects-v2 --bucket docshare-docs --prefix previews/ --max-keys 5
  - list-object-versions --bucket docshare-docs --max-keys 5
  - list-multipart-uploads --bucket docshare-docs
  - get-bucket-lifecycle-configuration --bucket docshare-docs
incident:
  duration_s: 900
  timeline:
  - at: 0
    load: 3
  - at: {min: 150, max: 420}
    fault: true
    set:
      uploads: {orphan_parts: true}
hints:
- Compare `s3_bucket_bytes` with what `s3_bucket_objects` and a listing of `docshare-docs` show.
- Which stored bytes count toward bucket usage without ever appearing in `ListObjectsV2`?
- Look at `bucket-stats` and compare the write operations `uploads` sends against the objects that finish.
quiz:
  questions:
  - id: start
    kind: time
    prompt: When did the unexplained storage start to grow? (to the minute)
    tolerance_s: 120
    hint: Look for the point where `s3_bucket_bytes` for `docshare-docs` diverges from `s3_bucket_objects`.
  - id: cause
    prompt: Where are the extra bytes?
    options:
    - {id: parts, label: "In parts of multipart uploads that were started and never completed or aborted"}
    - {id: previews, label: "In previews under `previews/`, which got larger"}
    - {id: versions, label: "In noncurrent versions of overwritten documents"}
    - {id: tmp, label: "In `tmp/` manifests that lifecycle no longer expires"}
    answer: parts
    explanation: >-
      Every large document is uploaded in parts. Since the change, `uploads`
      sends `CreateMultipartUpload` and `UploadPart` but never
      `CompleteMultipartUpload`, and it doesn't abort. The parts stay stored,
      and billed, with no object to show for them.
  - id: mechanism
    prompt: Why doesn't a listing of the bucket show those bytes?
    options:
    - {id: notobjects, label: "An unfinished upload isn't an object yet: only `ListMultipartUploads` and `ListParts` see it, and nothing removes it unless someone aborts it or a lifecycle rule does"}
    - {id: hidden, label: "The gateway leaves objects stored in parts out of listings until they have been read once"}
    - {id: eventual, label: "Listings are eventually consistent: the new objects appear after the bucket index catches up"}
    - {id: delimiter, label: "The parts are stored under a hidden prefix, which listings skip unless you name it explicitly"}
    answer: notobjects
    explanation: >-
      Parts belong to an upload, not to a key, until the upload is completed.
      They never expire on their own. The fix has two halves: abort in the
      client's error path, and add an `AbortIncompleteMultipartUpload` lifecycle
      rule so nothing a crashed client leaves behind lives forever.
  - id: evidence
    kind: query
    backend: victoriametrics
    language: metricsql
    prompt: Write a query that shows the number of unfinished multipart uploads, one series per bucket.
    must_include: [s3_bucket_incomplete_uploads]
    mistakes:
    - pattern: '(rate|increase|irate|deriv)\s*\(\s*s3_bucket_incomplete_uploads'
      message: "`s3_bucket_incomplete_uploads` is a gauge: it already holds the count. `rate()` of it shows how fast the count changes, not how many uploads are open."
    expect:
      value: {gte: 3, lte: 5000}
      top: {bucket: docshare-docs}
    hint: "`s3_bucket_incomplete_uploads` is a gauge with a `bucket` label."
    placeholder: max by (bucket) (...)
    explanation: The count only goes up. Each one is an upload's parts, held with nothing to show for them.
sources:
- "scenarios/docshare/app.py"
- "metric:s3_bucket_incomplete_uploads"
- "metric:s3_bucket_bytes"
- "target/botocore/data/s3/service-2.json#AbortIncompleteMultipartUpload"
---

**#finance, 09:40**: *"Storage on the docs cluster is growing much faster than
usual, but the document count is flat. Is thumbnailing writing huge previews?"*

The thumbnailer is the obvious suspect: it writes a preview for every document.
Yet previews are tiny, and finance is looking at billed bytes rather than key
counts. Normally, bytes and object counts climb together—find out why they
split apart.

## How to investigate

- **What is growing?** The *docshare on S3* dashboard plots each bucket's
  storage and object metrics side by side. In **Explore**, `s3_bucket_bytes`
  and `s3_bucket_objects` carry a `bucket` label.
- **Who is writing what?** `s3tap_requests_total` and `s3tap_bytes_total` break
  requests and bytes down by `service` and `op`.
- **What does the bucket actually hold?** Use the console (`bucket-stats`,
  listings, and bucket configuration) to inspect `docshare-docs` directly.

## Your job

1. Press **Start incident**. docshare runs normally for a few minutes before
   the fault triggers. The incident runs for 15 minutes.
2. Find **when** the growth started, **where** the extra bytes are going, and
   **why** a normal listing does not show them.
3. Prove it with a MetricsQL query in **Explore**.

> [!TIP]
> A bucket is billed for everything it stores—not just what `ListObjectsV2`
> returns.
