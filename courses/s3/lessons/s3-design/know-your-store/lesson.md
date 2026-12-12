---
title: Knowing your store
summary: Write a probe that tries five features on this store and reports which ones really work.
kind: code
minutes: 8
stage: judgment
sources:
- "docs/evidence/features.py"
- "docs/evidence/semantics.py"
- "api:/admin/bucket?stats"
- "target/ceph/rgw-options.txt#rgw_user_max_buckets"
concepts: [compatibility, cost-model, quotas]
assumes: [Your first object]
runtime: {timeout: 60}
s3:
  buckets:
  - name: data
checks:
- id: report
  type: probe
  title: Every feature in the report matches what the store does
  features: [if_none_match_put, sse_kms, object_lock, if_match_put, sse_s3]
  pass: All five answers match what the checker saw the store do.
  hint: Try each feature against the store and look at its answer. An accepted request is not yet proof that the feature did anything.
- id: exit
  type: exit
  title: The program finished without an error
hints:
- Wrap each attempt in `try`/`except ClientError` and look at `e.response["Error"]["Code"]`. A refusal can be 400, 403, 405 or 501, depending on the store.
- "Check the effect, not just the status: after an encrypted PUT, `head_object` says which encryption the store applied; after a refused create-only PUT, the old body should still be there."
- "For compare-and-swap, try both sides: a PUT with the current ETag should succeed, and one with a stale ETag should get 412."
---

"S3-compatible" means a store speaks the S3 protocol: the same requests,
signatures and XML. It does not mean every feature AWS S3 documents is
there, or answers the same way. The course has met several differences on
this lab's Ceph RGW already: SSE-S3 refused without a key management backend,
`If-Match` on a PUT answered 412 even with the right ETag, bucket logging
absent. StorageGRID, MinIO and others each have their own list, and the list
changes between versions.

Documentation lags and compatibility matrices are coarse. The reliable
answer comes from asking the store, in a test you can rerun after every
upgrade: try the feature, and check that it did what it claims.

### A probe that can be trusted

A probe has two halves: the attempt, and the evidence that it worked.

```python
def if_none_match_put():
    s3.put_object(Bucket=bucket, Key="probe/create-only", Body=b"first")
    try:
        s3.put_object(Bucket=bucket, Key="probe/create-only",
                      Body=b"second", IfNoneMatch="*")
        return False                 # overwritten: the header was ignored
    except ClientError as e:
        ...                          # refused: is the old body intact?
```

Three things make probes lie:

- **Accepted is not applied.** A store can accept a header it does not
  implement and carry on as if it were absent. A create-only PUT that
  succeeds over an existing key, or a compare-and-swap that accepts a stale
  ETag, means the condition is ignored. Test the case that should fail as
  well as the one that should succeed, and read the result back.
- **A read is not a write.** On this store, `GetBucketLogging` answers 200
  with an empty configuration, while `PutBucketLogging` answers 405
  MethodNotAllowed. Probe a feature by using it, not by reading its
  configuration.
- **Errors differ.** A missing feature can come back as 400
  InvalidArgument, 403 AccessDenied, 405 MethodNotAllowed or 501
  NotImplemented. Treat any refusal of a plain, valid request as "not
  supported", and log the code.

Probes write: keep them in a scratch bucket or prefix, and name any bucket
they create after your environment (here, with `BUCKET_PREFIX`).

### Limits and costs are part of the answer

Features are half the picture. The other half is limits and what you pay
for, and both differ by store and by how the operator configured it:

- **Quotas**: an operator can cap a user or bucket by bytes or object count;
  RGW then refuses writes with `QuotaExceeded`. RGW also caps buckets per user
  (`rgw_user_max_buckets`, 1,000 on this lab); AWS S3 has an account-wide
  bucket quota. A bucket-per-customer design meets these limits first.
- **What is counted**: storage includes noncurrent versions and the parts of
  unfinished multipart uploads; requests cost per call on AWS and per CPU
  cycle on your own gateways. RGW's Admin Ops API reports per-bucket usage
  (objects, bytes, index shards; a new bucket here has 11) to whoever runs
  the store; ask them for it.

### The task

The starter prints what the AWS documentation says for five features. Replace
each assumption with a probe, and print one JSON object of feature name to
`true` or `false`:

| Name | Supported when |
|---|---|
| `if_match_put` | a PUT with `IfMatch` set to the object's current ETag succeeds (and a stale ETag gets 412) |
| `if_none_match_put` | a PUT with `IfNoneMatch="*"` on an existing key is refused with 412, and the object is unchanged |
| `sse_s3` | a PUT with `ServerSideEncryption="AES256"` is stored encrypted that way |
| `sse_kms` | a PUT with `ServerSideEncryption="aws:kms"` and `SSEKMSKeyId="lab-key"` is stored encrypted that way |
| `object_lock` | a bucket can be created with `ObjectLockEnabledForBucket=True` (bonus: a locked version can't be deleted) |

After your program ends, the checker tries each feature itself and compares.
