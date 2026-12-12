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

### Public access block

A **public access block** is a bucket setting with four switches that override
policies and ACLs:

| Setting | Intended effect (AWS) |
|---|---|
| `BlockPublicAcls` | refuse requests that set a public ACL |
| `IgnorePublicAcls` | treat existing public ACLs as if they were private |
| `BlockPublicPolicy` | refuse a bucket policy that grants public access |
| `RestrictPublicBuckets` | ignore public statements in the existing policy |

On this store, measured in the lab: `BlockPublicAcls` refused every upload,
even a plain `PutObject` by the owner without any ACL; `IgnorePublicAcls` hid
the `public-read` grants; `BlockPublicPolicy` refused a public policy; and
`RestrictPublicBuckets` did not stop anonymous reads through a public policy
that was already in place. So a block is a second line here, not the fix: the
public statement and the public ACLs have to go.

## Common traps

- **Fixing only the policy.** Objects uploaded with `public-read` stay
  readable.
- **Fixing only the existing objects.** The nightly job makes a new public
  object every night.
- **Turning on every block switch.** On this store `BlockPublicAcls` also
  stops your own application from uploading.

### The task

The starter first replays last month's nightly export, as it happened (leave
that part alone), then runs tonight's job. Close the bucket to anonymous
readers: every existing object, and every object the job uploads from now on.
The partner (the peer) must keep reading `reports/`, and the owner must still
be able to upload.

After your program ends, the checker reads objects anonymously and as the
peer, and uploads as the owner.
