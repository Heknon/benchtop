---
title: Encryption at rest
summary: Store one object encrypted with the store's KMS key and one with a key only your application holds, and see who can read each.
kind: code
minutes: 7
stage: failure
sources:
- "target/botocore/data/s3/service-2.json#SSEKMSKeyId"
- "target/botocore/data/s3/service-2.json#SSECustomerKey"
- "target/botocore/data/s3/service-2.json#ServerSideEncryption"
- "target/ceph/rgw-options.txt#rgw_crypt_require_ssl"
concepts: [encryption]
assumes: [Your first object]
runtime: {timeout: 30}
s3:
  buckets:
  - name: data
checks:
- id: kms-stored
  type: objects
  title: "`payroll/2026-12.csv` is stored with SSE-KMS"
  keys: [payroll/2026-12.csv]
  where: {sse: "aws:kms"}
  hint: "SSE-S3 (`AES256`) is refused on this store. The KMS key here is `lab-key`."
- id: ssec-stored
  type: objects
  title: "`contracts/supplier-2027.pdf` is stored"
  keys: [contracts/supplier-2027.pdf]
- id: ssec-unreadable
  type: access
  title: Without its key, `contracts/supplier-2027.pdf` cannot be read, even by the owner
  attempts:
  - {as: owner, op: get, key: contracts/supplier-2027.pdf, expect: deny, fail: "The owner read `contracts/supplier-2027.pdf` without sending any key: the store can decrypt it on its own, or it is not encrypted at all."}
  hint: With SSE-C you send the key with every request that writes or reads the object; the store keeps only a hash of it.
- id: kms-readable
  type: access
  title: The SSE-KMS object reads back like any other object
  attempts:
  - {as: owner, op: get, key: payroll/2026-12.csv, expect: allow}
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "`put_object(..., ServerSideEncryption='aws:kms', SSEKMSKeyId='lab-key')`."
- "`put_object(..., SSECustomerAlgorithm='AES256', SSECustomerKey=key)` with a 32-byte key; send the same two parameters to `get_object`."
- "A failed encryption request should stop the program, not fall back to storing the file in the clear."
---

A disk pulled from a storage node, a backup tape, or a snapshot copied to the
wrong place: **encryption at rest** means none of these give away your data.
The question that separates the options is **who holds the key**.

| Option | Request parameters | Who holds the key | Who can read |
|---|---|---|---|
| SSE-S3 | `ServerSideEncryption="AES256"` | the store | anyone allowed by policy |
| SSE-KMS | `ServerSideEncryption="aws:kms"`, `SSEKMSKeyId` | a key management service | anyone allowed by policy (on AWS, also by the key's policy) |
| SSE-C | `SSECustomerAlgorithm="AES256"`, `SSECustomerKey` | your application | only a caller that sends the key |
| client-side | none: you encrypt before uploading | your application | only whoever has the key |

With **server-side** encryption the store encrypts on write and decrypts on
read, so to a reader with permission nothing changes. **SSE-KMS** names a key
in a key management service (AWS KMS, Vault, Barbican, KMIP servers); the
store asks it for a data key per object. On AWS, the KMS key has its own
policy and every use is logged, so access needs both the bucket's permission
and the key's.

With **SSE-C** your application sends a 256-bit key with every PUT and every
GET of the object. The store encrypts with it and keeps only a hash to verify
later requests. Lose the key and the object is gone: in the lab a `GET`
without the key answered `400 InvalidArgument`, and so did a `GET` with the
wrong one.

```python
s3.put_object(Bucket=bucket, Key="invoices/INV-1042.pdf", Body=data,
              SSECustomerAlgorithm="AES256", SSECustomerKey=key)    # key: 32 bytes
s3.get_object(Bucket=bucket, Key="invoices/INV-1042.pdf",
              SSECustomerAlgorithm="AES256", SSECustomerKey=key)
```

### What this store supports

Measured in the lab: SSE-S3 (`AES256`) is refused with `400 InvalidArgument`,
because it needs a key backend this store does not have configured; SSE-KMS
with the key id `lab-key` works, and `HeadObject` reports
`ServerSideEncryption: aws:kms` and `SSEKMSKeyId: lab-key`; SSE-KMS without a
key id, or with an unknown one, is refused. A bucket default
(`put_bucket_encryption` with `aws:kms` and `lab-key`) is accepted and applies
to plain uploads. AWS encrypts every new object with SSE-S3 by default; on
Ceph RGW and StorageGRID, encryption is whatever the operator configured.

The lab serves plain HTTP and has `rgw_crypt_require_ssl` turned off. RGW's
default is on: it refuses requests that send or ask for encryption keys
without TLS, since an SSE-C key in a plain HTTP header is a key given away.

## Common traps

- **Falling back silently.** Code that catches the encryption error and
  stores the file unencrypted "for now" is how unencrypted data ends up in a
  bucket everyone believes is encrypted.
- **SSE-C without a plan for the key.** It must be stored somewhere safe and
  sent with every read, by every service, forever.
- **Assuming SSE-S3 exists.** It is the AWS default and is missing here.

### The task

The starter asks for SSE-S3, gets refused, and stores both files in the clear.
Store `payroll/2026-12.csv` with SSE-KMS and the lab's key, and
`contracts/supplier-2027.pdf` with SSE-C under a key your program generates.
Read the SSE-C object back with its key to prove the round trip.

The checker looks at how each object is stored, and reads both as the owner
without sending any key.
