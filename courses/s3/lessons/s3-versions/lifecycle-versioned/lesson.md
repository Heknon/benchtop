---
title: Lifecycle in a versioned bucket
summary: An Expiration rule in a versioned bucket hides objects and frees nothing; add the rules that delete the data.
kind: code
minutes: 9
stage: failure
sources:
- "target/botocore/data/s3/service-2.json#NoncurrentVersionExpiration"
- "target/botocore/data/s3/service-2.json#ExpiredObjectDeleteMarker"
- "target/botocore/data/s3/service-2.json#LifecycleExpiration"
concepts: [lifecycle-versioned, noncurrent-cost, delete-markers]
assumes: [Your first lifecycle rule, Undeleting with delete markers]
runtime: {timeout: 30}
s3:
  buckets:
  - name: data
    versioning: true
    objects:
    - generate: {count: 6, key: "logs/app-{i:02d}.log", size: 2048, text: true}
    - {key: logs/app-06.log, body: "rotated", versions: 2}
    - {key: reports/2026-11.csv, body: "month,total\n11,5100\n", versions: 3}
    - {key: reports/2026-12.csv, body: "month,total\n12,4100\n", versions: 2}
  wait_days: 6
checks:
- id: hidden
  type: objects
  title: After the wait, `logs/` lists nothing
  prefix: logs/
  count: 0
  hint: The rule needs `Status` `Enabled` and an `Expiration` in days.
- id: data-gone
  type: versions
  title: No version of any log is stored any more
  prefix: logs/
  versions: 0
  hint: In a versioned bucket, expiring the current version keeps its data as a noncurrent version.
- id: markers-gone
  type: versions
  title: No delete marker is left under `logs/`
  prefix: logs/
  delete_markers: 0
  hint: A delete marker with nothing below it is still an entry in the bucket, until something removes it.
- id: reports-kept
  type: versions
  title: "`reports/` keeps every version (5), with the current ones readable"
  prefix: reports/
  versions: 5
  current: object
  hint: Rules for `logs/` must not reach `reports/`, whose history is kept for audits.
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "List the bucket with `list_object_versions` after the starter's run: what is under `logs/` now?"
- "`NoncurrentVersionExpiration` with `NoncurrentDays` deletes versions some days after they stopped being current."
- "`'Expiration': {'ExpiredObjectDeleteMarker': True}` removes markers with no versions below them; this lab refuses it in the same `Expiration` as `Days` (MalformedXML), so give it its own rule."
---

An `Expiration` rule on `logs/` works as expected in a plain bucket: old logs
vanish and storage drops. Put the exact same rule on a **versioned** bucket and
the logs disappear from `ListObjectsV2`, yet your storage bill does not budge.
Not a single byte was deleted.

## Why plain `Expiration` frees nothing in a versioned bucket

In a versioned bucket, `Expiration: {"Days": N}` behaves like a `DELETE`
without a version id: it pushes a **delete marker** on top of each current
object, turning the real data into a **noncurrent version** that stays stored
indefinitely.

Actually reclaiming space takes a three-stage cleanup:

| Action | What it does |
|---|---|
| `Expiration: {"Days": N}` | adds a delete marker on top of current objects after `N` days |
| `NoncurrentVersionExpiration: {"NoncurrentDays": N}` | permanently deletes versions `N` days after they became noncurrent |
| `Expiration: {"ExpiredObjectDeleteMarker": true}` | removes delete markers once no versions remain underneath them |

Here is how a single log object moves through all three stages (with 1-day
thresholds):

```text
Day 0:  v1 (current)
Day 1:  delete marker (current)  +  v1 (noncurrent)   <- Expiration
Day 2:  delete marker (current)  +  (v1 deleted!)     <- NoncurrentVersionExpiration
Day 3:  (delete marker removed; key completely gone)  <- ExpiredObjectDeleteMarker
```

Because `Days` and `ExpiredObjectDeleteMarker` cannot appear inside the same
`Expiration` block (the store rejects that with `MalformedXML`), split them
into two rules targeting the same prefix:

```json
[
  {
    "ID": "expire-staging",
    "Status": "Enabled",
    "Filter": {"Prefix": "staging/"},
    "Expiration": {"Days": 7},
    "NoncurrentVersionExpiration": {"NoncurrentDays": 7}
  },
  {
    "ID": "cleanup-staging-markers",
    "Status": "Enabled",
    "Filter": {"Prefix": "staging/"},
    "Expiration": {"ExpiredObjectDeleteMarker": true}
  }
]
```

Why bother removing leftover delete markers if they hold zero bytes? Every
expired marker is still an entry in the bucket's index. A bucket that expires
millions of objects a day without cleaning up markers accumulates millions of
empty tombstones, slowing down `ListObjectVersions` and growing index overhead.

## Common traps

- **Omitting the prefix on `NoncurrentVersionExpiration`.** A noncurrent rule
  with an empty filter wipes old versions across the *entire* bucket—including
  audit prefixes like `reports/`.
- **Assuming suspending versioning cleans up.** Suspending stops new versions;
  existing noncurrent versions stay stored forever until deleted or expired.
- **Combining `Days` and `ExpiredObjectDeleteMarker` in one `Expiration`.**
  The S3 schema forbids both in one block and fails with `MalformedXML`; give
  `ExpiredObjectDeleteMarker` its own rule.

## The task

The `data` bucket is versioned. `logs/` holds seven logs (one with an older
version), while `reports/` holds two reports with five versions kept for
audits. The starter only adds a 1-day `Expiration` on `logs/`. Extend the
lifecycle configuration so that, after the wait, nothing remains under `logs/`
(zero versions and zero delete markers), while `reports/` keeps all five
versions intact.

The checker waits up to six lab days and finishes as soon as all checks pass.
