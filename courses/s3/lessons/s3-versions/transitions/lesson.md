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
- "The lab's setup script, `deploy/store/ceph-lab.sh`, adds the store's second storage class to the default placement."
- "Try a PUT with `StorageClass='GLACIER'` and another with the class the setup script defines: which does the store accept?"
- "`'Transitions': [{'Days': 1, 'StorageClass': ...}]` is a list: a rule can move objects through several classes over time."
---

Old data is read rarely, but stored at the same price as data read every
minute. A **storage class** is a tier the store keeps objects in: AWS has
`STANDARD`, `STANDARD_IA`, `GLACIER_IR`, `GLACIER`, `DEEP_ARCHIVE` and more,
each cheaper to store and dearer (or slower) to read. A **transition** is a
lifecycle action that moves objects to another class after some days:

```json
{"ID": "archive-to-cold",
 "Status": "Enabled",
 "Filter": {"Prefix": "archive/"},
 "Transitions": [{"Days": 1, "StorageClass": "COLD"}]}
```

The object keeps its key, version id and content; listings and HEAD report the
new `StorageClass`.

### Every store names its tiers

Storage class names are not a standard. Each store defines its own, and the
same name can mean different things:

- On **AWS**, the classes are fixed. `GLACIER` and `DEEP_ARCHIVE` objects must
  be restored (`RestoreObject`, minutes to hours) before a GET works.
- On **Ceph RGW**, an operator defines classes per placement target, each
  backed by its own pool (faster disks, erasure coding, or a cloud tier). This
  lab's setup script adds one class, `COLD`, backed by the pool
  `default.rgw.cold.data`. Objects in it read back directly, with no restore.
- On **StorageGRID**, the grid administrator's ILM rules decide where objects
  are kept; a bucket's own lifecycle configuration can only expire objects.

An object PUT with a class the store doesn't define is refused: on this lab,
`StorageClass='GLACIER'` answers `InvalidArgument`. A lifecycle rule is a
different story. Run the starter and see what the store does with a rule that
names a class it doesn't have.

### The task

`archive/` holds last year's quarterly figures; `current/` this year's. Add a
rule that moves objects under `archive/` to the lab's cold class one day after
they were written. `current/` stays in `STANDARD`, and every archived object
must still read back.

The checker waits up to four lab days, then reads each object's storage class
and content.
