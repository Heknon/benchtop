---
title: A bucket that went public
summary: Customer exports are readable by anyone with the URL; close the bucket to anonymous readers while the partner keeps access.
kind: code
minutes: 7
stage: failure
sources:
- "target/botocore/data/s3/service-2.json#PutObjectAcl"
- "target/botocore/data/s3/service-2.json#PutPublicAccessBlock"
- "docs/evidence/policy_conditions.py"
concepts: [public-access, acls-legacy]
assumes: [Your first bucket policy]
runtime: {timeout: 30}
s3:
  identities: [peer]
  buckets:
  - name: data
    objects:
    - {key: reports/2026-q3.csv, body: "quarter,revenue\nq3,48200\n"}
    - {key: reports/2026-q4.csv, body: "quarter,revenue\nq4,51900\n"}
    - {key: charts/revenue-2026.svg, body: "<svg/>", content_type: image/svg+xml}
    policy:
      Version: "2012-10-17"
      Statement:
      - Sid: PartnerReadsReports
        Effect: Allow
        Principal: {AWS: ["{peer}"]}
        Action: ["s3:GetObject"]
        Resource: ["arn:aws:s3:::{bucket}/reports/*"]
      - Sid: PublicChart
        Effect: Allow
        Principal: "*"
        Action: ["s3:GetObject"]
        Resource: ["arn:aws:s3:::{bucket}/*"]
checks:
- id: anon-reports
  type: access
  title: Anonymous requests cannot read `reports/` or `charts/`
  attempts:
  - {as: anonymous, op: get, key: reports/2026-q3.csv, expect: deny}
  - {as: anonymous, op: get, key: charts/revenue-2026.svg, expect: deny}
  hint: Which statement in the bucket policy has `Principal` `*`, and which keys does its resource cover?
- id: anon-old-exports
  type: access
  title: Anonymous requests cannot read last month's export
  attempts:
  - {as: anonymous, op: get, key: exports/customers-2026-11.csv, expect: deny, fail: "An anonymous request read `exports/customers-2026-11.csv`. The bucket policy is not the only thing that can grant access to an object."}
  hint: An object's ACL can grant `READ` to the `AllUsers` group. `get_object_acl` shows it.
- id: anon-new-exports
  type: access
  title: Anonymous requests cannot read tonight's export
  attempts:
  - {as: anonymous, op: get, key: exports/customers-2026-12.csv, expect: deny, fail: "An anonymous request read `exports/customers-2026-12.csv`, which your program uploaded in this run."}
  hint: Look at what the nightly job sends with each upload.
- id: peer-reads
  type: access
  title: The partner can still read the reports
  attempts:
  - {as: peer, op: get, key: reports/2026-q3.csv, expect: allow}
  - {as: peer, op: get, key: reports/2026-q4.csv, expect: allow}
- id: owner-uploads
  type: access
  title: The owner can still upload
  attempts:
  - {as: owner, op: put, key: exports/customers-2027-01.csv, expect: allow, fail: "The owner's plain upload of `exports/customers-2027-01.csv` was refused. On this store one of the public access block settings refuses every PUT, not only public ones."}
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "Two mechanisms grant anonymous reads here: a bucket policy statement and object ACLs. Fixing one leaves the other."
- "`s3.put_object_acl(Bucket=bucket, Key=key, ACL='private')` resets an object's ACL to owner-only."
- "If you add a public access block on this store, try an ordinary upload afterwards."
---

A customer reports that a link to `exports/customers-2026-11.csv` opens in
any browser, no login needed. On S3, "public" means an **anonymous** request,
one with no signature at all, is allowed:

```text
$ curl -s -o /dev/null -w '%{http_code}\n' http://store/<bucket>/exports/customers-2026-11.csv
200
```

Two mechanisms can grant that, and a bucket can have both.

**A bucket policy with `Principal: "*"`.** `*` means everyone, including
anonymous callers. A statement written to publish one chart, with the resource
`<bucket>/*`, publishes every object in the bucket.

**ACLs.** Before bucket policies, S3 had access control lists: a short list of
grants on each bucket and each object. A **canned ACL** is a named preset
sent with the upload, for example `ACL="public-read"`, which grants `READ` to
the group `AllUsers`:

```python
s3.get_object_acl(Bucket=bucket, Key=key)["Grants"]
# [{'Grantee': {'Type': 'Group', 'URI': 'http://acs.amazonaws.com/groups/global/AllUsers'},
#   'Permission': 'READ'}, {... the owner, FULL_CONTROL}]
```

ACLs live on each object, so removing a policy statement does not remove them,
and an uploader that sends `public-read` keeps making new public objects. New
designs should not use ACLs at all: AWS disables them by default on new
buckets. Ceph RGW and StorageGRID still honour them.

## Public access block

A **public access block** adds four bucket-level safety switches on top of
policies and ACLs:

| Setting | Intended effect (AWS) |
|---|---|
| `BlockPublicAcls` | refuse requests that attach a public ACL |
| `IgnorePublicAcls` | ignore existing public ACLs as if they were private |
| `BlockPublicPolicy` | refuse saving a bucket policy that grants public access |
| `RestrictPublicBuckets` | ignore public statements in an existing bucket policy |

Test these switches against your store rather than assuming AWS parity. On this
Ceph RGW gateway, `BlockPublicAcls` refuses *every* `PutObject`—even plain
owner uploads with no ACL—and `RestrictPublicBuckets` does not stop anonymous
reads through an already-attached public policy. Treat public access blocks as
defence-in-depth, and remove the public policy statement and public ACLs
directly.

## Common traps

- **Fixing only the bucket policy.** Objects uploaded with `ACL="public-read"`
  remain publicly readable even after the policy statement is removed.
- **Fixing only existing objects.** If the nightly upload script still passes
  `ACL="public-read"`, every new export goes public again.
- **Enabling all four public access block switches blindly.** On this store,
  `BlockPublicAcls` breaks normal owner uploads too.

## The task

The starter replays last month's nightly export as it originally ran (leave
that setup intact), then runs tonight's upload job. Close the bucket to
anonymous readers for both existing objects and tonight's new export, while
keeping `reports/` readable by the partner (`peer`) and ensuring the owner can
still upload normally.

The checker tests anonymous reads across the bucket, partner reads on
`reports/`, and a fresh upload as the owner.
