---
title: Reviewing lifecycle rules
summary: Read lifecycle configurations as a reviewer would, and say what each one will really do on this store.
kind: quiz
minutes: 6
stage: failure
concepts: [lifecycle-rules, lifecycle-versioned]
assumes: [Your first lifecycle rule]
sources:
- "target/botocore/data/s3/service-2.json#LifecycleExpiration"
- "target/botocore/data/s3/service-2.json#LifecycleRuleFilter"
- "target/botocore/data/s3/service-2.json#NoncurrentVersionExpiration"
- "target/botocore/data/s3/service-2.json#Transition"
hints:
- For each rule, ask which objects the filter matches, and what the action does to a versioned and to a plain bucket.
- Every behaviour in these questions was measured in this track's lessons on this gateway.
quiz:
  questions:
  - id: prefix
    prompt: |
      A pull request adds this rule to a bucket holding `tmp/a.part`,
      `tmp-reports/weekly.csv`, `tmpfile.bin` and `reports/tmp/notes.txt`:

      ```json
      {"ID": "expire-tmp", "Status": "Enabled",
       "Filter": {"Prefix": "tmp"}, "Expiration": {"Days": 1}}
      ```

      Which objects expire?
    options:
    - {id: slash, label: "`tmp/a.part` only: the prefix is read as a folder name"}
    - {id: start, label: "`tmp/a.part`, `tmp-reports/weekly.csv` and `tmpfile.bin`"}
    - {id: all, label: "All four, since every key contains the string `tmp`"}
    - {id: none, label: "None: a prefix that does not end in `/` is refused"}
    answer: start
    explanation: "A prefix is compared character by character with the start of each key. `tmp` matches every key that begins with those three letters, folder-like or not, and never the middle of a key, so `reports/tmp/notes.txt` stays. Write `tmp/` when you mean the folder."
  - id: versioned
    prompt: |
      A versioned bucket gets one rule: `Expiration: {Days: 30}` on `logs/`.
      Sixty days later, what has happened to the bytes the old logs held?
    options:
    - {id: freed, label: "They are freed: each log was deleted once it was 30 days old"}
    - {id: kept, label: "They are still stored, as noncurrent versions under delete markers"}
    - {id: half, label: "Logs 30 to 60 days old are freed; the rest wait for the next pass"}
    - {id: refused, label: "Nothing: Expiration is refused on a versioned bucket"}
    answer: kept
    explanation: "In a versioned bucket, Expiration adds a delete marker to each current object, exactly like a DELETE without a version id. Listings look empty and usage does not drop. NoncurrentVersionExpiration deletes the data, and ExpiredObjectDeleteMarker removes the markers once nothing is left below them."
  - id: combined
    prompt: |
      To clean up abandoned uploads, someone proposes:

      ```json
      {"ID": "cleanup", "Status": "Enabled", "Filter": {},
       "Expiration": {"Days": 7},
       "AbortIncompleteMultipartUpload": {"DaysAfterInitiation": 7}}
      ```

      What does this rule do?
    options:
    - {id: uploads, label: "Aborts uploads open for a week; Expiration applies only to uploads too"}
    - {id: everything, label: "Aborts week-old uploads and expires every object a week after it was written"}
    - {id: refused, label: "The store refuses it: an empty filter is not allowed"}
    - {id: first, label: "Only the first action runs; a rule takes one action at a time"}
    answer: everything
    explanation: "Actions in one rule share its filter, and an empty filter matches the whole bucket. This lab accepts the rule as written (it reads back with `Prefix: ''`). The abort action alone, in its own rule, is the safe version."
  - id: marker
    prompt: |
      This configuration is refused with `MalformedXML` on this lab:

      ```json
      {"ID": "logs", "Status": "Enabled", "Filter": {"Prefix": "logs/"},
       "Expiration": {"Days": 1, "ExpiredObjectDeleteMarker": true}}
      ```

      What is the fix?
    options:
    - {id: split, label: "Move `ExpiredObjectDeleteMarker` into a second rule with its own `Expiration`"}
    - {id: string, label: "Send `ExpiredObjectDeleteMarker` as the string `\"true\"`"}
    - {id: version, label: "Turn versioning on first; the element is only parsed in versioned buckets"}
    - {id: noncurrent, label: "Put `ExpiredObjectDeleteMarker` inside `NoncurrentVersionExpiration`"}
    answer: split
    explanation: "An `Expiration` holds either `Days` (or `Date`) or `ExpiredObjectDeleteMarker`, not both. Two rules on the same prefix are fine: one adds the markers, the other removes markers with nothing left below them."
  - id: glacier
    prompt: |
      A rule copied from an AWS runbook transitions `archive/` to `GLACIER`
      after one day. The lab's gateway (whose classes are `STANDARD` and
      `COLD`) saves it without an error. What happens to `archive/` over the
      next few lab days?
    options:
    - {id: glacier, label: "Objects move to GLACIER and need a restore before they can be read"}
    - {id: cold, label: "The gateway maps the AWS name to its own cold class, `COLD`"}
    - {id: nothing, label: "Nothing visible: the objects stay `STANDARD` and readable"}
    - {id: deleted, label: "The objects are deleted, since their target class does not exist"}
    answer: nothing
    explanation: "Measured in the transitions lesson: the rule saved, and after four lab days every object still reported `STANDARD`. A PUT with `StorageClass='GLACIER'` is refused with `InvalidArgument`, but a lifecycle rule naming an unknown class is accepted and never acts. Read back storage classes after the first days of any new transition rule."
  - id: noncurrent-days
    prompt: |
      A rule has `NoncurrentVersionExpiration: {NoncurrentDays: 7}`. A report
      was first written 100 days ago and overwritten yesterday. When is its
      old version deleted?
    options:
    - {id: now, label: "On the next pass: it was written more than 7 days ago"}
    - {id: six, label: "About 6 days from now, 7 days after it stopped being current"}
    - {id: never, label: "Never: a version older than the rule is not affected"}
    - {id: hundred, label: "In about 93 days, once the new version is 100 days old"}
    answer: six
    explanation: "NoncurrentDays counts from the moment a version became noncurrent, that is, when the next version or a delete marker was written above it, not from when it was created. That gives you a fixed window to recover an overwrite, however old the object was."
---

Lifecycle rules are notoriously forgiving when you save them and unforgiving
when they run: a missing trailing slash, an empty filter, or an unknown storage
class saves without warning and only shows its effect hours or days later. Code
review is your main safety net.

Read each of these six proposed rules as a reviewer would. Ask which keys the
filter actually matches, how the action behaves in a plain versus versioned
bucket, and what the store does when a rule references something it cannot
honor.
