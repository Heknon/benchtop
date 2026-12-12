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

The partner from the last lesson can read `reports/q3.csv`, but their sync tool
starts by listing `reports/` to find new files, and that fails:

```text
peer cannot list reports/ AccessDenied
```

Reading and listing are different actions on different resources:

| Request | Action | Resource it is checked against |
|---|---|---|
| `GetObject reports/2026-q3.csv` | `s3:GetObject` | `arn:aws:s3:::<bucket>/reports/2026-q3.csv` |
| `ListObjectsV2 ?prefix=reports/` | `s3:ListBucket` | `arn:aws:s3:::<bucket>` |

A listing is a request on the **bucket**. Its prefix is a parameter of the
request, not part of a resource name, so a statement for
`s3:ListBucket` on `arn:aws:s3:::<bucket>/reports/*` matches nothing and grants
nothing. The store accepts such a policy without complaint; the lab's evidence
run shows the listing still denied.

To allow listing, the resource must be the bucket itself. On its own that
allows *every* listing, including the bucket root, which reveals every key
name in the bucket. Names leak information: `payroll/2026-12-bonus.csv` says
there was a bonus in December. To narrow it, add a **condition** on the
request's prefix:

```json
"Condition": {"StringLike": {"s3:prefix": ["invoices/*"]}}
```

`s3:prefix` is the `Prefix` parameter the client sent. `StringLike` compares
with wildcards (`*` matches any characters, `?` one). `StringEquals` compares
exactly, so `["invoices/"]` would allow `Prefix=invoices/` but not
`Prefix=invoices/2026/`.

Without list permission a reader also learns less from errors: a `GET` for a
missing key answers `404 NoSuchKey` to a caller who may list the bucket, and
`403 AccessDenied` to one who may not, so missing and forbidden keys look
the same. The lab's evidence run shows both.

## Common traps

- **`s3:ListBucket` on an object ARN.** Accepted, and grants nothing.
- **`s3:ListBucket` on the bucket, unconditioned.** The listing works, and so
  does a listing of the whole bucket.
- **Granting `s3:ListBucket` and expecting reads.** Listing returns names and
  sizes; reading still needs `s3:GetObject`.

### The task

The starter attaches the policy someone wrote: the read statement from last
time, plus a list statement that does not work. Fix the list statement so the
peer can list `reports/` and nothing else, and keep the reads as they are.

After your program ends, the checker lists `reports/`, the bucket root and
`payroll/` as the peer, and reads a report and a payroll file.
