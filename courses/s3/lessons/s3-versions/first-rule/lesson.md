---
title: Your first lifecycle rule
summary: Expire scratch files after a day with a lifecycle rule, and keep everything else.
kind: code
minutes: 7
stage: happy
sources:
- "target/botocore/data/s3/service-2.json#LifecycleRule"
- "target/ceph/rgw-options.txt#rgw_lc_debug_interval"
concepts: [lifecycle-rules]
assumes: [Your first object]
runtime: {timeout: 30}
s3:
  buckets:
  - name: data
    objects:
    - generate: {count: 12, key: "tmp/upload-{i:03d}.part", size: 2048}
    - {key: tmp-reports/weekly.csv, body: "week,total\n49,1200\n"}
    - {key: reports/tmp/notes.txt, body: "keep me"}
    - {key: reports/2026-11.csv, body: "month,total\n11,5100\n"}
    - {key: README.txt, body: "data bucket"}
  wait_days: 3
checks:
- id: rule
  type: bucket
  title: The bucket has an enabled rule that expires `tmp/` after one day
  lifecycle_has:
  - {prefix: "tmp/", expiration_days: 1, message: "No enabled rule expires objects under exactly `tmp/` after 1 day."}
  hint: A rule's filter prefix is compared character by character with the start of each key.
- id: expired
  type: objects
  title: After three lab days, `tmp/` is empty
  prefix: "tmp/"
  count: 0
  hint: The rule needs `Status` `Enabled`, and `Expiration` in days.
- id: kept
  type: objects
  title: Every object outside `tmp/` is still there
  keys: [tmp-reports/weekly.csv, reports/tmp/notes.txt, reports/2026-11.csv, README.txt]
  hint: '`tmp` without the slash also matches `tmp-reports/...`; a prefix only matches the start of a key, never the middle.'
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "`s3.put_bucket_lifecycle_configuration(Bucket=..., LifecycleConfiguration={'Rules': [...]})` replaces the bucket's whole lifecycle configuration."
- "Each rule dict has `ID`, `Status` (`'Enabled'`), `Filter` (`{'Prefix': ...}`), and `Expiration` (`{'Days': ...}`)."
- "Read it back with `get_bucket_lifecycle_configuration` and print it: what the store stored is what will run."
---

Every upload pipeline leaves scratch files behind—temporary parts, staging
exports, short-lived caches. Writing a cron job to list and delete them works
until the cron job silently breaks, hits rate limits, or runs with the wrong
prefix. **Lifecycle rules** (also called ILM, information lifecycle management)
hand that cleanup to the object store itself.

You attach a **lifecycle configuration** to a bucket: a list of rules, each
pairing a **filter** (which objects to match) with one or more **actions**
(expire or transition, and after how many days):

```json
{"Rules": [{
  "ID": "expire-staging",
  "Status": "Enabled",
  "Filter": {"Prefix": "staging/"},
  "Expiration": {"Days": 7}
}]}
```

Saving a rule does not delete anything immediately. Lifecycle runs
asynchronously in the background—typically once a day (midnight UTC eligibility
on AWS, or a periodic worker pass on Ceph RGW). You do not get a callback when
it finishes; objects simply disappear on the next pass after reaching the
configured age.

## How "days" work in this lab

Waiting 24 hours for a lesson would be painful, so this lab's gateway runs with
accelerated lifecycle time (`rgw_lc_debug_interval = 10`): **one lab day equals
10 seconds**. A rule with `Days: 1` expires objects once they are 10 seconds
old on the next worker pass. After your program finishes, the checker waits up
to three lab days and inspects what remains.

## Prefixes are string matches, not folders

Just like `ListObjectsV2`, a lifecycle `Filter.Prefix` matches the start of a
key character by character:

```text
Key                     Prefix="tmp"    Prefix="tmp/"
----------------------  --------------  -------------
tmp/upload-001.part     MATCH           MATCH
tmp-reports/weekly.csv  MATCH (oops!)   no match
reports/tmp/notes.txt   no match        no match
```

An empty filter (`{}` or `{"Prefix": ""}`) matches **every object in the
bucket**. Forgetting a prefix is the classic lifecycle outage: the rule saves
without error and, a day later, the entire bucket is empty.

## The task

The `data` bucket holds scratch files under `tmp/`, alongside
`tmp-reports/weekly.csv`, `reports/tmp/notes.txt`, `reports/2026-11.csv`, and
`README.txt`. Add a lifecycle rule that expires objects under `tmp/` after
1 day while leaving every other object untouched.

> [!NOTE]
> `put_bucket_lifecycle_configuration` replaces the bucket's **entire**
> lifecycle configuration. On a bucket that already has rules, always fetch
> them with `get_bucket_lifecycle_configuration` first and send them back
> alongside your additions.
