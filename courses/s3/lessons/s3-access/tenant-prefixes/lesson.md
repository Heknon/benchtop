---
title: One bucket, many tenants
summary: Two customers share a bucket; give each one's user a policy that reads, writes and lists its own prefix and nothing of the other's.
kind: code
minutes: 8
stage: failure
sources:
- "target/botocore/data/iam/service-2.json#PutUserPolicy"
- "target/ceph/rgw-options.txt#rgw_user_max_buckets"
- "docs/evidence/iam_accounts.py"
concepts: [prefix-access, tenancy-layout]
assumes: [Identity policies for applications]
runtime: {timeout: 30}
s3:
  account: true
  iam_users: [kestrel, kestrel-air]
  buckets:
  - name: data
    objects:
    - {key: kestrel/invoices/2026-11.pdf, body: "%PDF kestrel invoice 2026-11"}
    - {key: kestrel/contracts/lease.pdf, body: "%PDF kestrel lease"}
    - {key: kestrel-air/invoices/2026-11.pdf, body: "%PDF kestrel-air invoice 2026-11"}
    - {key: kestrel-air/manifests/flight-118.csv, body: "seat,name\n1A,...\n"}
checks:
- id: own-read-write
  type: access
  title: Each tenant reads and writes its own prefix
  attempts:
  - {as: kestrel, op: get, key: kestrel/invoices/2026-11.pdf, expect: allow}
  - {as: kestrel, op: put, key: kestrel/invoices/2026-12.pdf, expect: allow}
  - {as: kestrel-air, op: get, key: kestrel-air/invoices/2026-11.pdf, expect: allow}
  - {as: kestrel-air, op: put, key: kestrel-air/invoices/2026-12.pdf, expect: allow}
- id: own-list
  type: access
  title: Each tenant lists its own prefix
  attempts:
  - {as: kestrel, op: list, prefix: kestrel/, expect: allow}
  - {as: kestrel-air, op: list, prefix: kestrel-air/, expect: allow}
  - {as: kestrel-air, op: list, prefix: kestrel-air/invoices/, expect: allow}
  hint: Listing is granted on the bucket ARN, narrowed with a condition on `s3:prefix`.
- id: no-cross-read
  type: access
  title: Neither tenant can read or write the other's objects
  attempts:
  - {as: kestrel, op: get, key: kestrel-air/manifests/flight-118.csv, expect: deny, fail: "`kestrel` read `kestrel-air/manifests/flight-118.csv`: another tenant's passenger manifest."}
  - {as: kestrel, op: put, key: kestrel-air/invoices/2026-12.pdf, expect: deny, fail: "`kestrel` could write into `kestrel-air/`."}
  - {as: kestrel-air, op: get, key: kestrel/contracts/lease.pdf, expect: deny}
  hint: Compare the two tenants' prefixes character by character with the resource in `kestrel`'s policy. Where does a `*` stop matching?
- id: no-cross-list
  type: access
  title: Neither tenant can list the other's prefix or the whole bucket
  attempts:
  - {as: kestrel, op: list, prefix: "", expect: deny, fail: "`kestrel` could list the whole bucket, every tenant's file names included."}
  - {as: kestrel, op: list, prefix: kestrel-air/, expect: deny}
  - {as: kestrel-air, op: list, prefix: kestrel/, expect: deny}
  hint: An unconditioned `s3:ListBucket` on the bucket allows every listing.
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "Run the starter and read its output: which cross-tenant attempts succeed?"
- "A resource of `<bucket>/kestrel*` also matches `kestrel-air/...`. End every tenant prefix with `/`."
- "List permission: `s3:ListBucket` on `arn:aws:s3:::<bucket>` with `{\"StringLike\": {\"s3:prefix\": [\"<tenant>/*\"]}}`."
---

A document platform stores every customer's files in one bucket, under a
prefix per customer: `kestrel/`, `kestrel-air/`. Each customer's integration
gets its own user with keys. One wrong character in that user's policy and a
customer reads another customer's files, which is the incident that ends
contracts.

## Prefix per tenant vs. bucket per tenant

| Dimension | Bucket per tenant | Prefix per tenant |
|---|---|---|
| Isolation | separate bucket policy per tenant | one wrong wildcard exposes neighbouring tenants |
| Limits | capped by buckets per account (1,000 by default on RGW) | virtually unlimited |
| Lifecycle, versioning, quotas | configured cleanly per tenant | shared, or scoped via prefix filters |
| Per-tenant usage | direct from bucket stats | requires listing/summing or tagging |

Many platforms start with one shared bucket and isolate customers using **one
identity policy per tenant user**. Putting policies on each user keeps the
bucket policy small (AWS caps bucket policies at 20 KB).

A tenant's identity policy needs **two** statements—one for reading and writing
objects under its prefix, and one for listing narrowed to that prefix:

```json
{"Effect": "Allow", "Action": ["s3:GetObject", "s3:PutObject"],
 "Resource": "arn:aws:s3:::<bucket>/osprey/*"},
{"Effect": "Allow", "Action": "s3:ListBucket",
 "Resource": "arn:aws:s3:::<bucket>",
 "Condition": {"StringLike": {"s3:prefix": ["osprey/*"]}}}
```

That `/` before the `*` is your tenant boundary. Because `*` matches any
characters, `osprey*` matches `osprey/`, `osprey-labs/`, and `ospreyfinance/`
alike. Whenever customers choose their own names, two tenants will eventually
share a prefix.

(On AWS, a single shared policy can use the `${aws:username}` policy variable.
Ceph RGW 19.2 rejects `${aws:username}` inside an ARN with
`MalformedPolicyDocument`, so here each tenant gets a policy with its prefix
filled in directly.)

## Common traps

- **Omitting the trailing slash.** `kestrel*` leaks `kestrel-air/`.
- **Granting `s3:ListBucket` without an `s3:prefix` condition.** Every tenant
  can list the bucket root and see every other customer's filenames.
- **Testing only the happy path.** Confirming `kestrel` can read its own files
  proves nothing about isolation—always test cross-tenant requests too.

## The task

The lab created two IAM users, `kestrel` and `kestrel-air`, with keys in
`KESTREL_ACCESS_KEY_ID` / `KESTREL_SECRET_ACCESS_KEY` and
`KESTREL_AIR_ACCESS_KEY_ID` / `KESTREL_AIR_SECRET_ACCESS_KEY`. Run the starter
to see what leaks across tenants, then fix the policy template so each tenant
can read, write, and list only its own prefix.

The checker tests reads, writes, and listings for both tenants against their
own prefix, the other tenant's prefix, and the bucket root.
