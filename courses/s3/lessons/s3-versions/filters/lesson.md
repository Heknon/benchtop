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

A prefix is a blunt filter. `uploads/` holds documents still being edited,
which can go after a day, and finished ones, which must stay; their keys look
the same. `logs/` holds real logs and thousands of near-empty heartbeat files
written by a health check. Expire either prefix and you lose data you wanted.

A lifecycle **filter** can also look at an object's **tags** (key-value
pairs stored with the object, set on PUT or with `PutObjectTagging`) and its
**size**:

| Filter element | Matches objects |
|---|---|
| `Prefix` | whose key starts with the string |
| `Tag` | carrying this tag key with exactly this value |
| `ObjectSizeGreaterThan` | larger than N bytes |
| `ObjectSizeLessThan` | smaller than N bytes |
| `And` | matching every condition inside it (prefix, a list of `Tags`, size bounds) |

```json
{"ID": "expire-scratch-uploads",
 "Status": "Enabled",
 "Filter": {"And": {"Prefix": "uploads/",
                    "Tags": [{"Key": "stage", "Value": "scratch"}]}},
 "Expiration": {"Days": 1}}
```

A filter takes a single condition directly, or several under `And`, where all
of them must match. There is no `Or`: two independent conditions are two rules.
Rules in one configuration each need a unique `ID`; this lab refuses duplicates
with `InvalidArgument`.

Tags make the application, not the key layout, decide what is temporary: the
editor tags a document `stage=scratch` when it creates it, and retags it
`stage=final` when the user publishes. Lifecycle reads the tags at the time it
runs.

### Common traps

- **A tag filter without a prefix** applies to the whole bucket. Any object
  anywhere tagged `stage=scratch` expires, including ones another team tagged
  for its own reasons.
- **Swapping the size bounds.** `ObjectSizeGreaterThan: 1024` expires the real
  logs and keeps the heartbeats.
- **Two rules for one job.** A rule for the prefix and another for the tag are
  not a combination; each acts on its own, and the prefix rule expires the
  finished documents.

### The task

The starter prints every object with its size and tags. Add two rules to the
`data` bucket, each expiring objects one day after they were written:

- under `uploads/`, objects tagged `stage=scratch`;
- under `logs/`, objects smaller than 1 KiB (1,024 bytes).

Everything else stays. The checker waits up to three lab days (thirty seconds,
plus time for the worker) and then looks at what is left.
