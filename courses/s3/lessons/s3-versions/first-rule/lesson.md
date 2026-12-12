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
- "A rule: `{'ID': 'expire-tmp', 'Status': 'Enabled', 'Filter': {'Prefix': 'tmp/'}, 'Expiration': {'Days': 1}}`."
- "Read it back with `get_bucket_lifecycle_configuration` and print it: what the store stored is what will run."
---

Lifecycle rules, often called ILM (information lifecycle management), let the
store delete or move objects for you as they age. You attach a **lifecycle
configuration** to a bucket: a list of rules, each with a **filter** (which
objects) and **actions** (what happens to them, and after how long).

```json
{"Rules": [{
  "ID": "expire-tmp",
  "Status": "Enabled",
  "Filter": {"Prefix": "tmp/"},
  "Expiration": {"Days": 1}
}]}
```

Nothing happens when you save the rule. The store runs lifecycle in the
background, on its own schedule (once a day on most stores), and acts on
objects whose age has passed the threshold. On AWS, an object becomes eligible
at midnight UTC after it reaches the age. On Ceph RGW a worker walks the buckets
with rules in a daily window. Either way you are not told when it ran: you see
objects disappear.

### Lab days

Waiting days for a lesson is not practical, so the lab's gateway runs with
`rgw_lc_debug_interval = 10`: one lifecycle "day" lasts **ten seconds**. A rule
with `Days: 1` acts on objects older than ten seconds, on the next worker pass.
After your program ends, the checker waits up to three lab days (and a little
more for the worker) and then looks at what is left.

### Prefixes match the start of a key, character by character

A filter's `Prefix` is not a folder. `tmp` matches `tmp/a`, `tmp-reports/x`
and `tmpfile`. `tmp/` matches only keys that start with those four characters.
It never matches the middle of a key: `reports/tmp/notes.txt` is safe from a
`tmp/` rule.

An empty filter (`{}` or `{"Prefix": ""}`) matches **every object in the
bucket**. A typo there is the classic lifecycle accident: the rule saves fine
and, a day later, the bucket empties.

### The task

The `data` bucket holds upload scratch files under `tmp/`, and reports and a
README elsewhere. Add a rule that expires objects under `tmp/` one day after
they were written, and nothing else.

`put_bucket_lifecycle_configuration` replaces the whole configuration: if a
bucket already has rules, read them first and send them back with yours.
