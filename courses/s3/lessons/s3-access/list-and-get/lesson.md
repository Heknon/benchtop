---
title: Listing versus reading
summary: Let a partner list `reports/` as well as read it, without exposing the names of everything else in the bucket.
kind: code
minutes: 7
stage: failure
sources:
- "target/botocore/data/s3/service-2.json#ListObjectsV2"
- "target/botocore/data/s3/service-2.json#PutBucketPolicy"
concepts: [bucket-policy, policy-conditions]
assumes: [Your first bucket policy]
runtime: {timeout: 30}
s3:
  identities: [peer]
  buckets:
  - name: data
    objects:
    - {key: reports/2026-q3.csv, body: "quarter,revenue\nq3,48200\n"}
    - {key: reports/2026-q4.csv, body: "quarter,revenue\nq4,51900\n"}
    - {key: payroll/2026-11.csv, body: "name,salary\n..."}
    - {key: payroll/2026-12-bonus.csv, body: "name,bonus\n..."}
checks:
- id: peer-lists-reports
  type: access
  title: The peer can list `reports/`
  attempts:
  - {as: peer, op: list, prefix: reports/, expect: allow}
  hint: Listing is a request on the bucket, not on an object. Which resource does `s3:ListBucket` apply to?
- id: peer-reads-reports
  type: access
  title: The peer can still read the reports
  attempts:
  - {as: peer, op: get, key: reports/2026-q3.csv, expect: allow}
  - {as: peer, op: get, key: reports/2026-q4.csv, expect: allow}
- id: peer-no-other-listing
  type: access
  title: The peer cannot list the bucket root or `payroll/`
  attempts:
  - {as: peer, op: list, prefix: "", expect: deny, fail: "The peer could list the whole bucket, which shows every key name, payroll included."}
  - {as: peer, op: list, prefix: payroll/, expect: deny, fail: "The peer could list `payroll/`: the file names alone (`2026-12-bonus.csv`) say more than you meant to share."}
  hint: An `Allow` for `s3:ListBucket` on the bucket allows every listing unless a condition narrows it.
- id: peer-not-payroll
  type: access
  title: The peer cannot read `payroll/`
  attempts:
  - {as: peer, op: get, key: payroll/2026-11.csv, expect: deny}
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "Look at the second statement's `Resource`: an object ARN (`<bucket>/reports/*`) never matches a listing."
- "`s3:prefix` is the condition key that holds the `Prefix` parameter of a listing."
- "A condition block has the form `{\"StringLike\": {\"s3:prefix\": [...]}}`; `*` in a `StringLike` value matches any characters."
---

A partner can read `reports/2026-q3.csv` by exact key, yet their sync tool
fails immediately when it tries to list `reports/` for new files:

```text
peer cannot list reports/ AccessDenied
```

Reading an object and listing a bucket are two completely different actions
evaluated against two different ARNs:

| Request | Action | Resource checked |
|---|---|---|
| `GetObject reports/2026-q3.csv` | `s3:GetObject` | `arn:aws:s3:::<bucket>/reports/2026-q3.csv` (object ARN) |
| `ListObjectsV2 ?prefix=reports/` | `s3:ListBucket` | `arn:aws:s3:::<bucket>` (bucket ARN) |

Because `ListObjectsV2` targets the **bucket** itself, the `Prefix` is only a
query parameter—not part of the resource ARN. Writing `s3:ListBucket` with
`Resource: "arn:aws:s3:::<bucket>/reports/*"` saves without error, yet matches
nothing and grants nothing.

## Narrowing `s3:ListBucket` with `s3:prefix`

Granting `s3:ListBucket` on `arn:aws:s3:::<bucket>` with no condition lets the
caller list the *entire* bucket—including key names under `payroll/`. File
names alone leak sensitive information (`payroll/2026-12-bonus.csv`). Add a
**condition** on `s3:prefix` to restrict which prefixes the caller may list:

```json
"Condition": {"StringLike": {"s3:prefix": ["invoices/*"]}}
```

`s3:prefix` holds the `Prefix` parameter the client sent. `StringLike` allows
wildcards (`*` matches any characters, `?` matches one), so `"invoices/*"`
allows both `Prefix="invoices/"` and `Prefix="invoices/2026/"`. (`StringEquals`
would require an exact match and block deeper sub-prefixes.)

Note also how `s3:ListBucket` affects `GetObject` errors: when a caller asks
for a nonexistent key, a store returns `404 NoSuchKey` if they have list
permission, and `403 AccessDenied` if they do not—preventing callers from
probing which keys exist.

## Common traps

- **Putting `s3:ListBucket` on an object ARN (`<bucket>/reports/*`).** The
  store accepts the policy, and every listing still gets `AccessDenied`.
- **Granting `s3:ListBucket` on the bucket without a condition.** The partner
  can list the bucket root and see every key name in `payroll/`.
- **Expecting `s3:ListBucket` to allow reading objects.** Listing only returns
  key names and metadata; downloading bytes still requires `s3:GetObject`.

## The task

The starter attaches a bucket policy with a working read statement and a broken
list statement. Fix the list statement so the peer can list `reports/` (and
sub-prefixes under it) without listing the bucket root or `payroll/`, while
keeping reads working on `reports/` only.

The checker tests listings of `reports/`, the bucket root, and `payroll/` as
the peer, alongside reads of both a report and a payroll file.
