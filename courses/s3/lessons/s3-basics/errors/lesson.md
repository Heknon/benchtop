---
title: 403, 404 and what they mean
summary: Tell a missing key from a missing bucket and from a forbidden object, and stop retrying answers that will never change.
kind: code
minutes: 7
stage: failure
sources:
- "target/botocore/data/s3/service-2.json#NoSuchKey"
- "target/botocore/data/s3/service-2.json#NoSuchBucket"
- "target/botocore/data/s3/service-2.json#HeadObject"
concepts: [error-codes]
assumes: [Your first object]
runtime: {timeout: 30}
s3:
  identities: [peer]
  buckets:
  - name: data
    objects:
    - {key: shared/q3.csv, body: "quarter,revenue\nq3,48200\n"}
    - {key: private/salaries.csv, body: "name,salary\n..."}
    policy:
      Version: "2012-10-17"
      Statement:
      - {Sid: PeerReadsShared, Effect: Allow, Principal: {AWS: ["{peer}"]}, Action: ["s3:GetObject"], Resource: ["arn:aws:s3:::{bucket}/shared/*"]}
      - {Sid: PeerLists, Effect: Allow, Principal: {AWS: ["{peer}"]}, Action: ["s3:ListBucket"], Resource: ["arn:aws:s3:::{bucket}"]}
checks:
- id: missing
  type: output
  title: "A key that doesn't exist is reported as `missing`"
  regex: "^data/shared/q5\\.csv: missing$"
  fail: "The line for `data/shared/q5.csv` does not say `missing`; the store answered 404 NoSuchKey for it."
  pass: "`data/shared/q5.csv: missing`."
- id: forbidden
  type: output
  title: "An object the peer may not read is reported as `forbidden`"
  regex: "^data/private/salaries\\.csv: forbidden$"
  fail: "The line for `data/private/salaries.csv` does not say `forbidden`; the store answered 403 AccessDenied for it."
  pass: "`data/private/salaries.csv: forbidden`."
  hint: "403 says nothing about whether the object exists. It says you may not know."
- id: no-bucket
  type: output
  title: "A bucket that doesn't exist is reported as `no-bucket`"
  regex: "^archive/shared/q3\\.csv: no-bucket$"
  fail: "The line for `archive/shared/q3.csv` does not say `no-bucket`. The bucket was never created."
  pass: "`archive/shared/q3.csv: no-bucket`."
  hint: Both missing cases are 404. The error code in the response body tells them apart, and a HEAD response has no body.
- id: found
  type: output
  title: "The object that exists is still reported as `found`"
  regex: "^data/shared/q3\\.csv: found$"
  fail: "The line for `data/shared/q3.csv` does not say `found`, and the peer may read it."
  pass: "`data/shared/q3.csv: found`."
- id: no-retry
  type: requests
  title: Each failing lookup made one request, not several
  op: [GetObject, HeadObject]
  status: {gte: 400, lt: 500}
  count: 3
  label: 4xx-answered GetObject/HeadObject
  pass: Three failing lookups, three requests answered 4xx, no repeats.
  hint: A 403 or 404 is the store's final answer about this request. Asking again gets the same answer, later.
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "The code is in `e.response['Error']['Code']`: `NoSuchKey`, `NoSuchBucket`, `AccessDenied`, ..."
- "`head_object` fails with codes `404` and `403`, because a HEAD response has no body to carry the error code."
- "botocore already retries throttling and 5xx errors on its own; it never retries a 403 or a 404, and neither should a loop of yours."
---

A service asks the store for `invoices/INV-1042.pdf`. When the lookup fails, it
shows "not found" and the user re-uploads the invoice. Except that the object
was there all along: the service's key had lost its read permission, and the
store had answered **403**, not 404. Another service retries every failed
lookup three times "to be safe", so each typo in a key costs four requests
and a second of latency, and a misconfigured client multiplies its load on the
store by four.

### Status codes and error codes

A failed S3 request has an HTTP status and, in an XML body, an error **code**
that says more:

```xml
<Error><Code>NoSuchKey</Code><BucketName>run-…-data</BucketName>…</Error>
```

| Status | Code | Means | Retry? |
|---|---|---|---|
| 404 | `NoSuchKey` | the bucket exists; no object under this key | no |
| 404 | `NoSuchBucket` | no bucket of that name | no |
| 403 | `AccessDenied` | you may not do this (whether the object exists or not) | no |
| 403 | `SignatureDoesNotMatch`, `InvalidAccessKeyId` | wrong secret, clock or key | no |
| 400 | `InvalidBucketName`, `InvalidArgument`, ... | the request itself is wrong | no |
| 503 | `SlowDown` | the store is shedding load | yes, with backoff |
| 500 | `InternalError` | the store failed | yes, with backoff |

The 4xx errors are answers: the same request will get the same answer until
something else changes (an object is written, a policy edited). 5xx errors are
failures of the store, and botocore retries them, and 503s, on its own. A loop
that retries everything multiplies the load caused by every bug.

In boto3 both arrive as `botocore.exceptions.ClientError`; the details are in
`e.response`:

```python
except ClientError as e:
    e.response["Error"]["Code"]                       # "NoSuchKey"
    e.response["ResponseMetadata"]["HTTPStatusCode"]  # 404
```

### HEAD has no body

`HeadObject` returns headers only, so when it fails there is no XML to carry
the code: boto3 reports the code as `"404"` or `"403"`. Measured in this lab,
a HEAD on a key in a bucket that doesn't exist answered `404` with the code
`404`, exactly like a missing key. When you need to know *which* 404, use GET,
or check the bucket separately.

### Why a missing key can answer 403

Measured in this lab: a user allowed only `s3:GetObject` asked for a key that
doesn't exist and got **403 AccessDenied**. The same user with `s3:ListBucket`
as well got **404 NoSuchKey**. Telling someone "there is no such key" reveals
what the bucket holds, which is what `ListBucket` protects, so without it the
store will not say. AWS documents the same rule.

This run's peer has both permissions on the bucket, but may read only
`shared/`. So for the peer, a missing key under `shared/` is a clean 404, and
anything under `private/` is 403, whether it exists or not.

### The task

The program looks up four objects as the peer and prints one line for each,
`<bucket>/<key>: <result>`, where the result is one of `found`, `missing`
(no such key), `no-bucket` (no such bucket) or `forbidden`. The starter
retries every error three times and calls every failure `missing`. Fix
`lookup` so that it tells the cases apart, makes one request per lookup, and
lets errors it can't classify propagate instead of hiding them.

The checker reads your output lines and counts, in the tap, the requests that
were answered with a 4xx status.

### Common traps

- **Treating 403 as "doesn't exist".** The object may well exist; the caller
  can't see it. Report it as a permission problem, or you send users to
  re-create data that is there.
- **Using HEAD to classify.** It can't tell a missing key from a missing
  bucket.
- **Retrying 4xx.** The answer does not change, and the extra requests count
  against your rate limits and your bill.
