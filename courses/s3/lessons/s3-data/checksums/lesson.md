---
title: Checksums end to end
summary: Make the store refuse bytes that changed on the way with Content-MD5, keep a SHA-256 with every object, and verify it when reading.
kind: code
minutes: 7
stage: failure
sources:
- "target/botocore/data/s3/service-2.json#ContentMD5"
- "target/botocore/data/s3/service-2.json#ChecksumAlgorithm"
- "target/botocore/data/s3/service-2.json#ChecksumSHA256"
- "lessons/s3-data/checksums/wire.py#send"
concepts: [checksums, etags]
assumes: [Your first object]
runtime: {timeout: 30}
s3:
  buckets:
  - name: data
    objects:
    - key: invoices/2026-11-0003.pdf
      body: "%PDF-1.7 invoice 2026-11-0003\nline item 3\n"
      content_type: application/pdf
      metadata: {sha256: f6bfbf26b9252914ac3cac9f0f994946395cce7779d5d1421086b683af12eb06}
    - key: invoices/2026-11-0004.pdf
      body: "%PDF-1.7 invoice 2026-11-0004 (scanned 2026-11-30)"
      content_type: application/pdf
      metadata: {sha256: 8da33994825192eacb72f809307c2fc59ed19874245663091135d09c1ed7d50c}
checks:
- id: refused
  type: requests
  title: The store refused the damaged upload of invoice 0007
  op: PutObject
  key_prefix: invoices/2026-11-0007.pdf
  status: 400
  count: {min: 1}
  label: refused PutObject of invoice 0007
  fail: The store never refused an upload of `invoices/2026-11-0007.pdf`. The bytes it received differ from the original, and nothing told it so.
  hint: The store can only compare what it received with something you send along with the request, computed before the bytes left.
- id: not-stored
  type: objects
  title: The damaged invoice 0007 is not stored
  prefix: invoices/
  absent: [invoices/2026-11-0007.pdf]
- id: good-stored
  type: objects
  title: Invoices 0005, 0006 and 0008 are stored, each with a `sha256` in its metadata
  prefix: invoices/
  keys: [invoices/2026-11-0005.pdf, invoices/2026-11-0006.pdf, invoices/2026-11-0008.pdf]
  where: {metadata: {sha256: "~^[0-9a-f]{64}$"}}
  hint: User metadata is the `Metadata` dict of put_object; the value should be the hex SHA-256 of the original bytes.
- id: right-hash
  type: objects
  title: The stored `sha256` is the hash of the original bytes
  prefix: invoices/
  keys: [invoices/2026-11-0005.pdf]
  where: {metadata: {sha256: 999aa1da470947e0ba7136217c52f4763ce8cf92c99b1b9739ef2751d1125449}}
- id: reported
  type: output
  title: The refusal of invoice 0007 is reported with its error code
  regex: '2026-11-0007\.pdf.*BadDigest|BadDigest.*2026-11-0007\.pdf'
  fail: No output line names `invoices/2026-11-0007.pdf` together with the error code the store answered.
- id: finds-corrupt
  type: output
  title: The reader flags invoice 0003, whose bytes no longer match its hash
  regex: '(?m)^corrupt\s+invoices/2026-11-0003\.pdf\s*$'
  fail: No line reads `corrupt invoices/2026-11-0003.pdf`. That object's content does not match the `sha256` stored with it.
- id: passes-good
  type: output
  title: The reader passes the intact invoices 0004 and 0005
  regex: '(?m)^ok\s+invoices/2026-11-0004\.pdf\s*$[\s\S]*^ok\s+invoices/2026-11-0005\.pdf\s*$'
  fail: Invoices 0004 and 0005 match their stored hashes, but the output does not read `ok` for both.
  hint: "Compare like with like: a hex digest with a hex digest of the same algorithm."
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "`ContentMD5` is the base64 of the raw 16-byte MD5 digest, not the 32-character hex string."
- "`hashlib.sha256(data).hexdigest()` gives the 64-character hex form; store it in `Metadata={'sha256': ...}`. `get_object` returns it in `['Metadata']`."
- "Compute both from `data`, before it goes through `wire.send`."
---

An invoice scanner uploads PDFs to S3. Months later, one opens as corrupted
garbage. The object store insists the object is intact—it stored the exact
bytes it received. The bit flip happened *before* storage: a flaky NIC, a buggy
proxy terminating TLS, or bad memory along the path. TCP's 16-bit checksum is
too weak to catch every error, and TLS only protects bytes after they reach the
socket.

The only reliable defence is an **end-to-end checksum**: hash the original
bytes at the source, attach the hash to the upload, and let the store reject
anything that does not match before writing it:

```text
original bytes ──> compute Content-MD5 & SHA-256 here
      │
  [wire.send / proxies / network]  <-- bit flip happens here
      │
store: md5(received) == Content-MD5?
      no  -> 400 BadDigest (nothing stored)
      yes -> object stored
```

## Two S3 checksum mechanisms

| Header | Algorithm | Compatibility |
|---|---|---|
| `Content-MD5` | base64 of the raw 16-byte MD5 digest | universal across AWS S3, Ceph RGW, StorageGRID, MinIO |
| `x-amz-checksum-crc32`, `-crc32c`, `-sha1`, `-sha256` | base64 of named digest | newer; enforced and stored on AWS, varies on other stores |

Always verify how your store handles the newer `x-amz-checksum-*` headers
before trusting them. On this Ceph RGW 19.2 gateway, a mismatched
`Content-MD5` is immediately rejected with `400 BadDigest`, whereas a
mismatched `x-amz-checksum-sha256` or `x-amz-checksum-crc32` is silently
accepted and stored.

## Why the SDK's automatic checksum is not enough

Recent versions of `botocore` automatically attach a CRC32 checksum to uploads
(`request_checksum_calculation = when_supported`). That does not protect you
here for two reasons:

1. `botocore` hashes the bytes *it receives*—if corruption happened earlier in
   your pipeline (or inside a helper like `wire.send`), the SDK faithfully
   checksums the already-corrupted bytes.
2. Not every store validates `x-amz-checksum-crc32`.

Compute both digests from the original bytes yourself before anything touches
them:

```python
md5_b64 = base64.b64encode(hashlib.md5(payload).digest()).decode()
sha256_hex = hashlib.sha256(payload).hexdigest()
s3.put_object(
    Bucket=bucket,
    Key=key,
    Body=payload,
    ContentMD5=md5_b64,
    Metadata={"sha256": sha256_hex},
)
```

## Verifying on read

Bytes can also be damaged at rest, in transit back to a reader, or by a buggy
rewrite. Because an object's ETag is not a reliable content hash (multipart and
SSE-KMS objects do not use a plain MD5 ETag), storing your own hex SHA-256 in
user metadata (`x-amz-meta-sha256`) gives every reader a portable way to verify
integrity on any S3 store.

## The task

`wire.py` (read-only, next to your program) simulates the transport from the
scanner to the store and corrupts one byte of invoice `0007`. The bucket
already contains invoices `0003` and `0004`, each with a `sha256` metadata
entry.

1. Upload invoices `0005` through `0008` with `ContentMD5` (so the store
   rejects damaged bytes) and `Metadata={"sha256": ...}` (hex SHA-256), both
   computed from the **original** bytes before `wire.send`. If the store
   refuses an upload, print the key and error code and continue.
2. Read back every object under `invoices/`, hash the downloaded bytes, compare
   against its `sha256` metadata, and print `ok <key>` or `corrupt <key>`.
