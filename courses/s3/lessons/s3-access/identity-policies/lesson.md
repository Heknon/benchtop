---
title: Identity policies for applications
summary: Give an ingest service its own user and an identity policy that lets it write `incoming/` and nothing else.
kind: code
minutes: 8
stage: options
sources:
- "target/botocore/data/iam/service-2.json#PutUserPolicy"
- "target/botocore/data/iam/service-2.json#CreateAccessKey"
- "docs/evidence/iam_accounts.py"
concepts: [policy-evaluation, prefix-access]
assumes: [Your first bucket policy]
runtime: {timeout: 30}
s3:
  account: true
  iam_users: [ingest]
  buckets:
  - name: data
    objects:
    - {key: incoming/2026-12-11.csv, body: "order,amount\n1041,18.50\n1042,7.25\n"}
    - {key: reports/daily.csv, body: "day,orders\n2026-12-11,2\n"}
    - {key: config/pricing.json, json: {currency: EUR, vat: 0.21}}
checks:
- id: ingest-writes
  type: access
  title: The `ingest` user can write new files under `incoming/`
  attempts:
  - {as: ingest, op: put, key: incoming/2026-12-12.csv, expect: allow}
  hint: An identity policy has no `Principal`; it applies to the user it is attached to. The object ARN is `arn:aws:s3:::<bucket>/incoming/*`.
- id: ingest-cannot-read
  type: access
  title: The `ingest` user cannot read or list what it wrote
  attempts:
  - {as: ingest, op: get, key: incoming/2026-12-11.csv, expect: deny}
  - {as: ingest, op: list, prefix: incoming/, expect: deny}
  hint: A wildcard action such as `s3:*` or `s3:*Object` grants reads as well as writes.
- id: ingest-stays-in-incoming
  type: access
  title: The `ingest` user cannot touch other prefixes or delete
  attempts:
  - {as: ingest, op: put, key: reports/daily.csv, expect: deny}
  - {as: ingest, op: put, key: config/pricing.json, expect: deny}
  - {as: ingest, op: delete, key: incoming/2026-12-11.csv, expect: deny}
  hint: A resource of `<bucket>/*` covers every key in the bucket, `reports/` and `config/` included.
- id: owner-still
  type: access
  title: The account root still reads everything
  attempts:
  - {as: owner, op: get, key: reports/daily.csv, expect: allow}
  - {as: owner, op: get, key: config/pricing.json, expect: allow}
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "The IAM API lives at the same endpoint as S3: `iam = boto3.client('iam')` picks up the lab's endpoint and your (account root) keys."
- "`iam.put_user_policy(UserName='ingest', PolicyName=..., PolicyDocument=json.dumps(policy))`: the document has `Effect`, `Action` and `Resource`, but no `Principal`."
- "Writing an object is one action, `s3:PutObject`. Reading (`s3:GetObject`), listing (`s3:ListBucket`) and deleting (`s3:DeleteObject`) are separate actions."
---

An ingest service drops order files into `incoming/`. If it runs with your
keys, a bug or a leaked config file can read every report, overwrite the
pricing config, or delete the bucket's contents. The fix is a user of its own
that can do exactly one thing.

A bucket policy, the last lesson's tool, is attached to a bucket and names who
may use it. An **identity policy** is attached to a user (or group, or role) and
says what that user may do, on any bucket:

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Action": ["s3:GetObject"],
    "Resource": ["arn:aws:s3:::orders-data/reports/*"]
  }]
}
```

There is no `Principal`: the principal is whoever the policy is attached to.
The rest reads like a bucket policy statement.

| | Bucket policy | Identity policy |
|---|---|---|
| attached to | one bucket | a user, group or role |
| says | who may do what to this bucket | what this user may do, anywhere |
| managed with | the S3 API (`PutBucketPolicy`) | the IAM API (`PutUserPolicy`) |
| good for | sharing a bucket with others | giving each application exactly its job |

The store evaluates both together, with the same rules: an explicit `Deny`
anywhere wins, otherwise any `Allow` from either kind grants the request,
otherwise it is denied. A user with no policies can do nothing, even in a
bucket its own account owns.

### Users, accounts and the IAM API

IAM users live in an **account**. On AWS every bucket already belongs to one.
Ceph RGW added accounts in 19.2 (Squid): an account's **root** user creates IAM
users, their access keys and their policies through the IAM API, which RGW
serves at the same endpoint as S3. StorageGRID has tenant accounts with users
and groups, managed through its own tenant API rather than IAM.

For this run the lab created an account. Your keys are its root's, and it
created one IAM user for you, `ingest`, with an access key
(`iam.create_access_key`) in `INGEST_ACCESS_KEY_ID` and
`INGEST_SECRET_ACCESS_KEY`. It has no policy yet, so it can do nothing.

```python
iam = boto3.client("iam")      # same endpoint and keys as S3
iam.put_user_policy(UserName="ingest", PolicyName="...", PolicyDocument=json.dumps(policy))
```

A user can hold several inline policies, each under its own name; putting a
policy under an existing name replaces it.

## Common traps

- **A wildcard action.** `s3:*` on `incoming/*` lets the service read back and
  delete every file it was given; `s3:*Object` does too. Name the action.
- **The whole bucket.** `arn:aws:s3:::<bucket>/*` is every key: the service
  could overwrite `config/pricing.json`.
- **Write-only feels wrong, and is right.** An ingest service never needs to read
  what it dropped off. If a file must be checked, a different user does it.

### The task

Attach an identity policy to `ingest` that lets it write new objects under
`incoming/` and do nothing else: no reads, no listing, no deletes, no other
prefix. Then, as `ingest`, upload a file and try to read one back.

After your program ends, the checker uses the `ingest` keys to write, read,
list and delete in several prefixes, and reads as the account root.
