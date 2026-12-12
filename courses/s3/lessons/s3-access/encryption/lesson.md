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
import os

# SSE-KMS: the store asks KMS to encrypt/decrypt on your behalf
s3.put_object(
    Bucket=bucket, Key="invoices/INV-1042.pdf", Body=data,
    ServerSideEncryption="aws:kms", SSEKMSKeyId="lab-key",
)

# SSE-C: your app supplies a 32-byte (256-bit) key on every PUT and GET
key = os.urandom(32)
s3.put_object(
    Bucket=bucket, Key="invoices/INV-1043.pdf", Body=data,
    SSECustomerAlgorithm="AES256", SSECustomerKey=key,
)
s3.get_object(
    Bucket=bucket, Key="invoices/INV-1043.pdf",
    SSECustomerAlgorithm="AES256", SSECustomerKey=key,
)
```

## What this store supports

Unlike AWS S3 (which encrypts every new object with SSE-S3 by default), private
stores only support the encryption backends their operator configured. On this
Ceph RGW gateway:

- **SSE-S3 (`AES256`)** is refused with `400 InvalidArgument`.
- **SSE-KMS (`aws:kms`)** works with `SSEKMSKeyId="lab-key"` (missing or
  unknown key ids are refused), and objects read back transparently with a
  plain `GET`.
- **SSE-C** works with any 32-byte key; reading without the key or with a
  wrong key fails with `400 InvalidArgument`.

(The lab runs over plain HTTP with `rgw_crypt_require_ssl` disabled. In
production RGW keeps it on by default so SSE-C keys are never sent in the clear
over unencrypted HTTP.)

## Common traps

- **Falling back silently to unencrypted storage.** Catching an encryption
  error and storing the object in the clear "for now" is how sensitive files
  end up unencrypted in a bucket everyone assumes is protected.
- **Using SSE-C without a key-management plan.** Lose the 32-byte key and the
  object is permanently unreadable.
- **Assuming SSE-S3 is always available.** Always test your store's encryption
  modes before deploying.

## The task

The starter asks for SSE-S3, catches the error, and falls back to storing both
files unencrypted. Fix it so that:

1. `payroll/2026-12.csv` is stored with **SSE-KMS** using `lab-key`.
2. `contracts/supplier-2027.pdf` is stored with **SSE-C** using a 32-byte key
   your program generates, then read back with that same key to confirm the
   round trip.

The checker verifies each object's encryption state and confirms that the
owner can read the SSE-KMS object without a key while the SSE-C object cannot
be read without its key.
