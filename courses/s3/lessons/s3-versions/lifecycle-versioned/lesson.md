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

The rule from the first lifecycle lesson, `Expiration` after one day on
`logs/`, does its job in a plain bucket: the logs disappear and the space comes
back. Put the same rule on a versioned bucket and the logs disappear from
listings, but the bucket's usage does not drop. Nothing was deleted.

In a versioned bucket, **Expiration** acts like a DELETE without a version id:
it adds a delete marker on top of each current object. The data becomes a
noncurrent version and stays. Measured on this lab with a one-day rule on
`tmp/` (`docs/evidence/lifecycle_timing.out`):

```text
t=  0.1s  current: tmp/a tmp/b ...   noncurrent: 2  markers: none
t= 10.4s  current: (no tmp/)         noncurrent: 4  markers: tmp/a tmp/b
```

Freeing the space takes two more actions:

| Action | What it does |
|---|---|
| `Expiration: {Days: N}` | adds a delete marker to current objects N days old (versioned bucket) |
| `NoncurrentVersionExpiration: {NoncurrentDays: N}` | permanently deletes versions N days after they became noncurrent |
| `Expiration: {ExpiredObjectDeleteMarker: true}` | removes a delete marker that has no versions left below it |

Each runs on a lifecycle pass, so a log goes in steps. Measured on this lab
with these three actions on `logs/` (one lab day is ten seconds):

```text
t= 0 s   3 current
t=17 s   3 delete markers (current), 3 noncurrent versions
t=33 s   noncurrent versions deleted
t=34 s   markers removed: nothing left under logs/
```

The noncurrent versions and the leftover markers went in the same pass: the
marker rule acts once the versions below a marker are gone.

A leftover marker holds no data, but every one is an entry that listings of
versions page through and that the store keeps in its index. A bucket that
expires millions of objects a day without removing markers slows down its own
version listings.

### Common traps

- **A noncurrent rule with no filter.** It deletes old versions everywhere,
  including history someone needs. Give it the same prefix as the expiration.
- **Expecting suspension to clean up.** Suspending versioning stops new
  versions; it deletes none of the old ones.
- **Days and ExpiredObjectDeleteMarker in one Expiration.** The schema allows
  one or the other; this lab answers `MalformedXML`.

### The task

The `data` bucket is versioned. `logs/` holds seven logs (one with an older
version); `reports/` holds two reports with five versions in all, kept for
audits. The starter adds the one-day expiration on `logs/`. Extend the
configuration so that, after the wait, nothing of `logs/` is stored: no
versions and no delete markers. `reports/` keeps every version.

The checker waits up to six lab days and stops as soon as every check passes.
