---
title: Bucket per tenant or prefix per tenant
summary: Weigh a bucket for each customer against one shared bucket with a prefix each, on limits, access, deletion, cost reports and retention.
kind: quiz
minutes: 6
stage: judgment
concepts: [tenancy-layout, cost-model]
assumes: [One bucket, many tenants]
sources:
- "target/ceph/rgw-options.txt#rgw_user_max_buckets"
- "target/ceph/rgw-options.txt#rgw_lc_max_rules"
- "api:/admin/bucket?stats"
quiz:
  questions:
  - id: limit
    prompt: |
      A document service on Ceph RGW gives every customer a bucket, all
      created by one service user. It has 800 customers and signs up 50 a
      week. Three of the gateway's settings on this lab:

      ```
      rgw_lc_max_rules = 1000
      rgw_max_listing_results = 1000
      rgw_user_max_buckets = 1000
      ```

      What stops the service first?
    options:
    - {id: listing, label: "Listing: ListBuckets gets too slow past about 1,000 buckets"}
    - {id: buckets, label: "Creating buckets: the service user may own at most 1,000"}
    - {id: rules, label: "Lifecycle: all of a user's buckets together hold at most 1,000 rules"}
    - {id: none, label: "Nothing: bucket count is unlimited, only the bytes stored count"}
    answer: buckets
    explanation: "`rgw_user_max_buckets` is 1,000 here: starting from 800 customers and adding 50 a week, the service user hits its 1,001st CreateBucket in just four weeks. An operator can raise it per user, and AWS S3 has an account-wide bucket quota you can ask to raise. Either way, a design that needs one bucket per customer depends on a limit someone else controls."
  - id: isolation
    prompt: |
      The service moves to one shared bucket, with every customer's objects
      under `tenants/<customer>/`. Each customer's integration has its own
      IAM user. How do you stop customer `c042`'s user from reading other
      customers' objects?
    options:
    - {id: acl, label: "A private ACL on every object, so only the uploading user can read it later"}
    - {id: keys, label: "Nothing more: each user's own access keys already limit it to what it wrote"}
    - {id: cannot, label: "It can't be done in one bucket: S3 permissions stop at the bucket level"}
    - {id: policy, label: "A policy on `tenants/c042/*` objects, and ListBucket only with `s3:prefix`"}
    answer: policy
    explanation: "Policies can name object ARNs down to a prefix, and listing is limited with the `s3:prefix` condition key on `s3:ListBucket`. It is one policy per tenant identity (or one policy with a variable such as `${aws:username}`, where the store supports it), and the access lessons build exactly this. ACLs are legacy and per object; access keys identify a user but grant nothing by themselves."
  - id: offboard
    prompt: |
      A customer leaves and asks for all their data to be deleted. Which
      statement is true?
    options:
    - {id: bucket, label: "Bucket per tenant is one call: DeleteBucket removes the bucket and everything in it"}
    - {id: prefix, label: "Prefix per tenant is one call: DeleteObjects accepts a prefix and removes everything under it"}
    - {id: both, label: "Both layouts need every object and version deleted; a lifecycle rule can do it in the background"}
    - {id: neither, label: "Neither works with versioning on: versioned objects can only be removed by the store's operator"}
    answer: both
    explanation: "DeleteBucket refuses a bucket that still holds objects, versions or open uploads, and DeleteObjects takes a list of up to 1,000 keys, not a prefix. Either way something deletes every object: your program, page by page, or a lifecycle rule (expire current and noncurrent versions, abort uploads) on the bucket or the prefix, which the store runs for you. A bucket per tenant does let you delete the empty bucket at the end."
  - id: cost-report
    prompt: |
      Finance wants each customer's stored bytes every month. Which layout
      gives it without your program walking the objects?
    options:
    - {id: bucket, label: "Bucket per tenant: the store already keeps usage per bucket"}
    - {id: prefix, label: "Prefix per tenant: the store keeps usage per prefix as well"}
    - {id: either, label: "Either: a ListObjectsV2 response reports the total size of a prefix"}
    - {id: neither, label: "Neither: usage is only ever reported per user, never finer"}
    answer: bucket
    explanation: "Stores account usage per bucket: RGW's Admin Ops bucket stats (objects, bytes), AWS's storage metrics per bucket. Nothing reports per prefix, and a listing returns keys and sizes, so per-prefix totals mean walking the prefix (one request per 1,000 keys) or an inventory report where the store has one. Tag or count at write time if you need per-tenant numbers in a shared bucket."
  - id: retention
    prompt: |
      In the shared bucket, free-tier customers' files expire after 30 days
      and paid customers' after 7 years. There are 40,000 customers, and a
      lifecycle configuration holds at most 1,000 rules (AWS S3, and
      `rgw_lc_max_rules` here). How should the keys be laid out?
    options:
    - {id: tag, label: "Keep `tenants/<customer>/` and add one rule per customer, split across 40 buckets"}
    - {id: tier, label: "Put the tier before the customer, `free/<customer>/...`, one rule per tier"}
    - {id: date, label: "Put the upload date first, `2026-12-12/<customer>/...`, with one rule per day"}
    - {id: job, label: "Keep `tenants/<customer>/`, no rules; a nightly job lists the bucket and deletes"}
    answer: tier
    explanation: "Lifecycle rules select by prefix (and by tags), so the attribute that decides retention belongs at the front of the key: two rules cover every customer. A customer who upgrades means copying their objects to the other prefix, the price of this layout. Tagging each object with its tier is the alternative where the store supports tag filters; a nightly listing job is the expensive one."
hints:
- For each question, ask what the store does per bucket that it can't do per prefix, and the reverse.
- Bucket-level things are limited in number; prefix-level things are limited to what a key's start can express.
---

Choosing between **one bucket per customer** and **one shared bucket with a
prefix per customer** is one of the hardest S3 decisions to undo later. Both
work fine with ten customers; the trade-offs show up at hundreds or thousands:

| Capability | Bucket-level | Prefix-level |
|---|---|---|
| Settings (versioning, Object Lock, CORS, default encryption) | per bucket | shared across the bucket |
| Access isolation | separate bucket policy | object ARN + `s3:prefix` condition |
| Lifecycle & notifications | whole bucket | scoped by prefix (up to rule limit) |
| Deletion & offboarding | `DeleteBucket` still requires an empty bucket first | delete every key/version under the prefix |
| Storage usage & billing | tracked natively per bucket | requires listing, inventory, or app tracking |

Many production platforms land in the middle: a bucket per environment, region,
or data sensitivity tier, with customer prefixes inside. Use that model to
work through these five design scenarios.
