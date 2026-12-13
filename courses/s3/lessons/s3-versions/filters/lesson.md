---
title: "Filters: prefix, tags and size"
summary: Expire exactly the objects you mean by combining a prefix with a tag or a size in one rule.
kind: code
minutes: 8
stage: options
sources:
- "target/botocore/data/s3/service-2.json#LifecycleRuleFilter"
- "target/botocore/data/s3/service-2.json#LifecycleRuleAndOperator"
- "target/botocore/data/s3/service-2.json#ObjectSizeLessThan"
concepts: [lifecycle-rules]
assumes: [Your first lifecycle rule]
runtime: {timeout: 30}
s3:
  buckets:
  - name: data
    objects:
    - generate:
        count: 7
        key: "uploads/doc-{i:02d}.pdf"
        size: 3000
        tags: {stage: "{stage}"}
        vars: {stage: [scratch, final, scratch, scratch, final, scratch, final]}
    - generate: {count: 5, key: "logs/web-{i:02d}.log", size: 64, text: true}
    - generate: {count: 3, key: "logs/api-{i:02d}.log", size: 4096, text: true}
    - {key: reports/draft.csv, body: "month,total\n12,4100\n", tags: {stage: scratch}}
    - {key: reports/2026-11.csv, body: "month,total\n11,5100\n", tags: {stage: final}}
    - {key: README.txt, body: "data bucket"}
  wait_days: 3
checks:
- id: scratch-gone
  type: objects
  title: After the wait, no object under `uploads/` is tagged `stage=scratch`
  prefix: uploads/
  where: {tags: {stage: scratch}}
  count: 0
  hint: The rule needs both conditions, the prefix and the tag, and `Status` `Enabled`.
- id: final-kept
  type: objects
  title: Uploads tagged `stage=final` are still there
  keys: [uploads/doc-01.pdf, uploads/doc-04.pdf, uploads/doc-06.pdf]
  hint: A prefix on its own matches every upload, finished or not.
- id: small-logs-gone
  type: objects
  title: After the wait, no object under `logs/` is smaller than 1 KiB
  prefix: logs/
  where: {size: {lt: 1024}}
  count: 0
  hint: Sizes in a filter are in bytes.
- id: big-logs-kept
  type: objects
  title: The logs of 1 KiB and more are still there
  keys: [logs/api-00.log, logs/api-01.log, logs/api-02.log]
  hint: "`ObjectSizeGreaterThan` and `ObjectSizeLessThan` are easy to swap."
- id: others-kept
  type: objects
  title: Nothing outside `uploads/` and `logs/` was expired
  keys: [reports/draft.csv, reports/2026-11.csv, README.txt]
  hint: "`reports/draft.csv` is tagged `stage=scratch` too. A tag filter without a prefix applies to the whole bucket."
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "A filter holds one condition directly (`{'Prefix': ...}`, `{'Tag': {...}}`, `{'ObjectSizeLessThan': n}`), or several under `{'And': {...}}`."
- "Inside `And`, tags are a list: `'Tags': [{'Key': 'stage', 'Value': 'scratch'}]`, next to `Prefix` and the size bounds."
- "Two independent clean-ups are two rules, each with its own `ID`, in the same `Rules` list."
---

A prefix alone is often too blunt. `uploads/` holds both unfinished drafts (safe
to expire after a day) and published documents (must be kept)—with identical key
patterns. `logs/` holds real application logs mixed with thousands of tiny
64-byte health-check heartbeats. Expiring either prefix outright deletes data
you wanted to keep.

## Combining prefix, tags, and size

A lifecycle **filter** can match on **object tags** (mutable key-value pairs set
at upload or via `PutObjectTagging`) and **object size** in bytes, not just
prefix:

| Filter element | Matches objects that… |
|---|---|
| `Prefix` | have a key starting with this exact string |
| `Tag` | carry this single tag `{"Key": ..., "Value": ...}` |
| `ObjectSizeGreaterThan` | are **strictly larger** than `N` bytes (`size > N`) |
| `ObjectSizeLessThan` | are **strictly smaller** than `N` bytes (`size < N`) |
| `And` | satisfy **every** condition inside it (`Prefix`, a list of `Tags`, and/or size bounds) |

```json
{
  "ID": "expire-wip-drafts",
  "Status": "Enabled",
  "Filter": {
    "And": {
      "Prefix": "drafts/",
      "Tags": [{"Key": "status", "Value": "wip"}]
    }
  },
  "Expiration": {"Days": 7}
}
```

A `Filter` holds either a single condition directly (`{"Prefix": ...}`) or
multiple conditions wrapped in `{"And": {...}}`, where all of them must match.
Notice the singular vs. plural naming: a standalone filter uses `Tag` (a dict),
while inside `And` it uses `Tags` (a list of dicts). There is no `Or`
operator—two independent cleanup policies belong in two separate rules, each
with its own unique `ID` (duplicate IDs fail with `InvalidArgument`).

Tags decouple retention from key naming: an app can tag an object
`stage=scratch` on creation and retag it `stage=final` when published without
ever moving the key. Lifecycle evaluates tags at the time it runs.

## Common traps

- **A tag filter without a prefix.** A standalone tag filter scans the *entire*
  bucket, expiring objects under other prefixes (like `reports/draft.csv`) that
  happen to share the same tag.
- **Swapping `ObjectSizeLessThan` and `ObjectSizeGreaterThan`.** Reversing them
  expires the real logs and keeps the tiny heartbeats.
- **Splitting an `And` condition into two rules.** Two separate rules act as an
  *OR*—a prefix-only rule expires finished documents too. Combine conditions
  inside `Filter.And`.

## The task

The starter prints every object in `data` with its size and tags. Add **two**
lifecycle rules, each expiring matching objects after 1 day:

1. Objects under `uploads/` tagged `stage=scratch`.
2. Objects under `logs/` smaller than 1 KiB (1,024 bytes).

Everything else must stay intact. The checker waits up to three lab days
(~30 seconds plus worker time) and inspects what remains.
