---
title: Storage classes and transitions
summary: Move ageing objects to a cheaper storage class with a transition rule, using a class this store actually has.
kind: code
minutes: 7
stage: failure
sources:
- "target/botocore/data/s3/service-2.json#Transition"
- "target/botocore/data/s3/service-2.json#TransitionStorageClass"
- "deploy/store/ceph-lab.sh"
concepts: [storage-classes]
assumes: [Your first lifecycle rule]
runtime: {timeout: 30}
s3:
  buckets:
  - name: data
    objects:
    - {key: archive/2025/q1.csv, body: "quarter,total\n1,14200\n"}
    - {key: archive/2025/q2.csv, body: "quarter,total\n2,15100\n"}
    - {key: archive/2025/q3.csv, body: "quarter,total\n3,13900\n"}
    - {key: archive/2025/q4.csv, body: "quarter,total\n4,16800\n"}
    - {key: current/2026-11.csv, body: "month,total\n11,5100\n"}
    - {key: current/2026-12.csv, body: "month,total\n12,4100\n"}
  wait_days: 4
checks:
- id: cold
  type: objects
  title: After the wait, every object under `archive/` is in storage class `COLD`
  prefix: archive/
  where: {storage_class: COLD}
  all: true
  count: 4
  hint: The rule was saved. Compare the class it names with the classes this store defines.
- id: readable
  type: objects
  title: Archived objects still read back with their content
  keys: [archive/2025/q1.csv, archive/2025/q4.csv]
  where: {storage_class: COLD, body_contains: "quarter,total"}
  hint: Both keys must report `COLD` and still return their CSV content.
- id: current-standard
  type: objects
  title: Objects under `current/` stay in `STANDARD`
  prefix: current/
  where: {storage_class: STANDARD}
  all: true
  count: 2
  hint: A transition rule's prefix decides what moves.
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "This lab's Ceph RGW defines one extra storage class alongside `STANDARD`: `COLD`."
- "Try a PUT with `StorageClass='GLACIER'` versus `StorageClass='COLD'` to see how the store reacts to an unknown class."
- "`'Transitions': [{'Days': 1, 'StorageClass': ...}]` is a list so a rule can step objects through multiple tiers over time."
---

Last year's quarterly reports are almost never read, yet they sit on the same
expensive tier as hot application data. **Storage classes** let a store keep
ageing data on cheaper media (slower disks, erasure-coded pools, or cold
archives), and a lifecycle **transition** moves objects between classes
automatically after a set number of days:

```json
{
  "ID": "tier-old-exports",
  "Status": "Enabled",
  "Filter": {"Prefix": "exports/"},
  "Transitions": [{"Days": 30, "StorageClass": "ARCHIVE_TIER"}]
}
```

A transition never changes an object's key, version id, or bytes; only its
`StorageClass` changes in `HEAD` and listings.

## Storage class names are store-specific

Unlike `PutObject` or `GetObject`, storage class names are **not** portable
across S3 vendors:

- **AWS S3** uses fixed tiers (`STANDARD`, `STANDARD_IA`, `GLACIER_IR`,
  `GLACIER`, `DEEP_ARCHIVE`). Objects in `GLACIER` or `DEEP_ARCHIVE` cannot be
  read with a plain `GET` until you restore them with `RestoreObject`.
- **Ceph RGW** lets the cluster operator define custom class names per
  placement target (for instance, `COLD` backed by a separate pool). Objects
  transitioned to an on-cluster Ceph class stay immediately readable without a
  restore step.
- **StorageGRID** controls tier placement through grid-level ILM policies;
  bucket lifecycle rules can only expire objects.

Here is the trap: if you send a `PutObject` with a storage class the store does
not recognize (such as `GLACIER` on a Ceph cluster that does not define it),
the store immediately rejects it with `InvalidArgument`. A **lifecycle
transition rule** naming an unknown class behaves differently—run the starter
first and watch what happens.

## The task

`archive/` holds last year's quarterly reports; `current/` holds this year's.
Update the lifecycle rule so objects under `archive/` transition to this
store's cold storage class (`COLD`) after 1 day while `current/` stays in
`STANDARD` and every archived object remains readable.

The checker waits up to four lab days and then verifies each object's
`StorageClass` and content.
