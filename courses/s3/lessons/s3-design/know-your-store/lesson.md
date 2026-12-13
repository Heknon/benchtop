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

Your service ran cleanly on AWS S3 for two years. You deploy it against a
private S3-compatible store and things start breaking in subtle ways: a feature
returns `405 MethodNotAllowed`, a header is accepted with `200` yet silently
ignored, or a bucket limit hits much earlier than expected.

"S3-compatible" means a store speaks the S3 wire protocol—not that it
implements every AWS feature identically. Ceph RGW, StorageGRID, and MinIO each
have their own quirks, and those quirks change across versions. Compatibility
tables go stale fast; the only reliable source of truth is an **automated
probe** you can run against your actual store before shipping and after every
upgrade.

## Writing a probe that does not lie

A trustworthy probe has two halves: **attempt the feature**, then **verify the
actual effect**:

```python
def probe_if_none_match_put():
    s3.put_object(Bucket=bucket, Key="probe/create-only", Body=b"first")
    try:
        s3.put_object(
            Bucket=bucket, Key="probe/create-only",
            Body=b"second", IfNoneMatch="*",
        )
        return False  # overwritten: header was ignored
    except ClientError:
        body = s3.get_object(Bucket=bucket, Key="probe/create-only")["Body"].read()
        return body == b"first"
```

Watch out for three ways probes give false positives:

- **Accepted (`200`) does not mean enforced.** A store can accept a header it
  ignores. Always test both the positive case (what should succeed) and the
  negative case (what should be refused), and read back the stored result.
- **A `GET` is not a `PUT`.** A store may answer `200` to `GetBucketLogging`
  with an empty config even when `PutBucketLogging` returns `405
  MethodNotAllowed`. Always probe by exercising the write path.
- **Unsupported error codes vary.** Missing features can return `400
  InvalidArgument`, `403 AccessDenied`, `405 MethodNotAllowed`, or `501
  NotImplemented`. Treat any refusal of a valid request as unsupported and log
  the error code.

Keep probes isolated in a scratch prefix (and prefix any temporary bucket names
with `BUCKET_PREFIX`).

## The task

The starter prints AWS's documented defaults for five features without asking
the store. Replace each assumption with a real probe and print one JSON object
mapping each feature name to `true` or `false`:

| Feature | Report `true` when… |
|---|---|
| `if_match_put` | a `PUT` with `IfMatch` set to the current ETag succeeds **and** one with a stale ETag returns `412` |
| `if_none_match_put` | a `PUT` with `IfNoneMatch="*"` on an existing key returns `412` and leaves the original body intact |
| `sse_s3` | a `PUT` with `ServerSideEncryption="AES256"` succeeds and `head_object` confirms `AES256` |
| `sse_kms` | a `PUT` with `ServerSideEncryption="aws:kms"` and `SSEKMSKeyId="lab-key"` succeeds and `head_object` confirms `aws:kms` |
| `object_lock` | a bucket can be created with `ObjectLockEnabledForBucket=True` (using `BUCKET_PREFIX`) |

After your program finishes, the checker probes the same five features itself
and compares its findings with your JSON report.
