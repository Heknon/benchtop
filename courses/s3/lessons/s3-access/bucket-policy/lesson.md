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

Every bucket belongs to one owner, and by default only the owner can do
anything with it. Another user, even one on the same store, gets
`AccessDenied`. To share, you attach a **bucket policy**: a JSON document that
says who may do what to which resources.

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Sid": "PartnerReadsReports",
    "Effect": "Allow",
    "Principal": {"AWS": ["arn:aws:iam:::user/partner"]},
    "Action": ["s3:GetObject"],
    "Resource": ["arn:aws:s3:::my-bucket/reports/*"]
  }]
}
```

- **Principal**: who the statement applies to. A user is named by its ARN. On
  AWS that includes the account number; on Ceph RGW a user outside any account
  is `arn:aws:iam:::user/<uid>`, and an account user is
  `arn:aws:iam::<account-id>:user/<name>`. The lab gives you the peer's ARN in
  `PEER_ARN`, so your program works on either.
- **Action**: S3 operations as `s3:<Operation>`, such as `s3:GetObject`,
  `s3:PutObject`, `s3:DeleteObject` and `s3:ListBucket`. Wildcards such as
  `s3:Get*` are allowed and easy to regret.
- **Resource**: the bucket (`arn:aws:s3:::my-bucket`) for bucket operations like
  listing, or objects (`arn:aws:s3:::my-bucket/reports/*`) for object
  operations. The `*` in a resource matches any characters, slashes included.

### How a request is decided

The store gathers every statement that applies to the request: the bucket
policy, and the caller's own (identity) policies if it has any. Then:

1. If any applicable statement **denies** the request, it is denied.
2. Otherwise, if any statement **allows** it, it is allowed.
3. Otherwise it is denied. Nothing is allowed by default.

Later lessons are about rule 1. Here you only need to allow precisely.

### The task

The lab created a second user for this run, the **peer**. Its access keys are
in `PEER_ACCESS_KEY_ID` and `PEER_SECRET_ACCESS_KEY`, and its ARN is in
`PEER_ARN`. Write a bucket policy that lets the peer read objects under
`reports/`: no other prefix, no writes, no deletes. The checker then tries
reads, writes and deletes as the peer, and as you.

Try it yourself before the checker does: make a second client with the peer's
keys and attempt a read of `reports/q3.csv` and of `payroll/2026-11.csv`.
