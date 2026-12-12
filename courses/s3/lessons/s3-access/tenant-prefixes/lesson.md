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

### Prefix per tenant or bucket per tenant

| | Bucket per tenant | Prefix per tenant |
|---|---|---|
| isolation | a policy per bucket; a mistake affects one bucket | one wrong pattern exposes neighbours |
| limits | buckets per user or account (1,000 by default on RGW; the lab's account reports `max_buckets: 1000`) | none in practice |
| lifecycle, versioning, quotas | per tenant, naturally | shared, or filtered by prefix |
| per-tenant usage | bucket stats | sum the listing, or tag objects |

Many platforms start with a prefix per tenant and isolate with **one identity
policy per tenant user**, as here. Policies attach to the user, so the bucket
policy does not grow with every tenant (bucket policies are limited in size:
20 KB on AWS).

A tenant's policy needs three statements: object reads and writes on its
prefix, and listing narrowed to its prefix:

```json
{"Effect": "Allow", "Action": ["s3:GetObject", "s3:PutObject"],
 "Resource": "arn:aws:s3:::<bucket>/osprey/*"},
{"Effect": "Allow", "Action": "s3:ListBucket",
 "Resource": "arn:aws:s3:::<bucket>",
 "Condition": {"StringLike": {"s3:prefix": ["osprey/*"]}}}
```

The `/` before the `*` is the isolation. A `*` in a resource or a
`StringLike` value matches any characters, so `osprey*` matches `osprey/`, and
also `osprey-labs/` and `ospreyfinance/`: every tenant whose name starts with
yours. Tenant names are chosen by customers; sooner or later two share a
beginning.

On AWS, one policy with the variable `${aws:username}` in the resource
(`<bucket>/${aws:username}/*`) serves every tenant user. Ceph RGW 19.2 refused
that policy in the lab with `MalformedPolicyDocument` (the resource is "not a
valid ARN"), so here each tenant gets a policy with its prefix written in.

## Common traps

- **A prefix without its trailing slash.** `kestrel*` covers `kestrel-air/`.
- **Listing without a condition.** Each tenant can read every other tenant's
  file names, even when it cannot open the files.
- **Testing only the happy path.** Each tenant reading its own files proves
  nothing about isolation; try the neighbour's.

### The task

The lab created two IAM users in the run's account, `kestrel` and
`kestrel-air`, with keys in `KESTREL_ACCESS_KEY_ID` and
`KESTREL_AIR_ACCESS_KEY_ID` (and the matching `_SECRET_ACCESS_KEY`). The
starter gives each a policy from one template, then tries a few requests as
each tenant. Run it, read what leaks, and fix the template so each tenant can
read, write and list its own prefix and nothing of the other's.

The checker reads, writes and lists as both tenants, in their own prefixes,
in each other's, and at the bucket root.
