---
title: Your first bucket policy
summary: Give a second user read access to one prefix of your bucket, and nothing more.
kind: code
minutes: 8
stage: happy
sources:
- "target/botocore/data/s3/service-2.json#PutBucketPolicy"
concepts: [bucket-policy, policy-evaluation]
assumes: [Your first object]
runtime: {timeout: 30}
s3:
  identities: [peer]
  buckets:
  - name: data
    objects:
    - {key: reports/q3.csv, body: "quarter,revenue\nq3,48200\n"}
    - {key: reports/q4.csv, body: "quarter,revenue\nq4,51900\n"}
    - {key: payroll/2026-11.csv, body: "name,salary\n..."}
checks:
- id: peer-reads-reports
  type: access
  title: The peer can read objects under `reports/`
  attempts:
  - {as: peer, op: get, key: reports/q3.csv, expect: allow}
  - {as: peer, op: get, key: reports/q4.csv, expect: allow}
  hint: The resource for objects is `arn:aws:s3:::<bucket>/reports/*`, and the action is `s3:GetObject`.
- id: peer-not-payroll
  type: access
  title: The peer cannot read `payroll/`
  attempts:
  - {as: peer, op: get, key: payroll/2026-11.csv, expect: deny}
  hint: A resource of `<bucket>/*` covers every key in the bucket, payroll included.
- id: peer-cannot-write
  type: access
  title: The peer cannot write or delete anything
  attempts:
  - {as: peer, op: put, key: reports/q5.csv, expect: deny}
  - {as: peer, op: delete, key: reports/q3.csv, expect: deny}
  hint: '`s3:*` grants writes and deletes too: grant only the action the peer needs.'
- id: owner-still
  type: access
  title: You (the owner) still have full access
  attempts:
  - {as: owner, op: get, key: payroll/2026-11.csv, expect: allow}
  - {as: owner, op: put, key: reports/q5.csv, expect: allow}
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "The peer's identity is in `PEER_ARN`; use it as the statement's `Principal`: `{'AWS': [peer_arn]}`."
- "Bucket ARN: `arn:aws:s3:::BUCKET`; object ARNs: `arn:aws:s3:::BUCKET/prefix/*`."
- "`s3.put_bucket_policy(Bucket=bucket, Policy=json.dumps(policy))`: the policy is a JSON string."
---

A partner needs to pull files from `reports/` in your bucket, while `payroll/`
in the same bucket must stay completely private. You could hand them your own
access keys—giving them full access to everything—or you can keep them on
their own credentials and attach a **bucket policy** that opens only
`reports/` for reading.

By default, only the bucket owner can touch a bucket; every other user gets
`AccessDenied`. A bucket policy is a JSON document attached to the bucket that
spells out who may do what to which keys:

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Sid": "PartnerReadsExports",
    "Effect": "Allow",
    "Principal": {"AWS": ["arn:aws:iam:::user/partner"]},
    "Action": ["s3:GetObject"],
    "Resource": ["arn:aws:s3:::my-bucket/exports/*"]
  }]
}
```

- **`Principal`**: who the statement applies to, identified by an ARN (the lab
  gives you the peer's exact ARN in `PEER_ARN`, so your code works on both AWS
  and Ceph RGW without hard-coding account formats).
- **`Action`**: the S3 operations being granted, written as `s3:<Operation>`
  (such as `s3:GetObject`, `s3:PutObject`, `s3:DeleteObject`, `s3:ListBucket`).
  Avoid broad wildcards like `s3:*` or `s3:Get*`.
- **`Resource`**: the target ARN. Bucket-level operations like listing target
  the bucket (`arn:aws:s3:::my-bucket`); object operations target keys
  (`arn:aws:s3:::my-bucket/exports/*`). A `*` matches any characters, slashes
  included.

## How a request is evaluated

When a request arrives, the store collects every statement that matches the
caller, action, and resource (from the bucket policy and any identity policies
on the caller), then applies three rules in order:

1. If any matching statement says **`Deny`**, the request is **denied**.
2. Otherwise, if any matching statement says **`Allow`**, the request is
   **allowed**.
3. Otherwise, the request is **denied by default**.

Trace how that works on your bucket once you allow `s3:GetObject` on
`reports/*`:

```text
peer GET reports/q3.csv     -> matches Allow  -> ALLOWED
peer GET payroll/2026-11.csv -> no match      -> DENIED (default)
peer PUT reports/q5.csv     -> action mismatch -> DENIED (default)
```

## The task

The lab created a second user for this run, the **peer**, with keys in
`PEER_ACCESS_KEY_ID` and `PEER_SECRET_ACCESS_KEY` and its ARN in `PEER_ARN`.
Attach a bucket policy that lets the peer read objects under `reports/`—no
other prefix, no writes, and no deletes.

Before letting the checker run, try it yourself in your script: build a second
client with the peer's credentials and attempt to read both `reports/q3.csv`
and `payroll/2026-11.csv`.
