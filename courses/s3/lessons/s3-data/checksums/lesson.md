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

An invoice scanner uploads PDFs. Months later, one opens as garbage. The
store says the object is fine: it holds exactly the bytes it received. The
damage happened before that, on the way: a bad network card, a proxy with a
bug, a flipped bit in RAM. TCP's own checksum is 16 bits and misses some
corruption; TLS would catch it on the wire, but not in a buggy hop that
terminates TLS, nor before the bytes reach the socket.

The defence is a checksum computed **at the source**, sent with the bytes,
and checked by the store before it stores anything:

```text
original bytes ──> MD5 / SHA-256 computed here
      │
  [network, proxies, ...]  ← damage happens here
      │
store: hash of what arrived == hash in the request?
      no  -> 400 BadDigest, nothing stored
      yes -> stored
```

S3 offers two ways to send it:

| Header | Algorithm | Notes |
|---|---|---|
| `Content-MD5` | MD5, base64 of the 16-byte digest | the original; supported by every S3 store |
| `x-amz-checksum-crc32`, `-crc32c`, `-sha1`, `-sha256` | as named, base64 | newer; AWS checks it and keeps it with the object |

Support for the newer headers varies, and this lab shows why you check
rather than assume. On this gateway (Ceph RGW 19.2), a PutObject whose
`Content-MD5` did not match the body was refused with `400 BadDigest`. A
PutObject whose `x-amz-checksum-sha256` or `x-amz-checksum-crc32` did not
match was **stored anyway**, and HEAD and GET with checksum mode on returned
no checksum. Send `Content-MD5` when you need the store to refuse damaged
bytes, until you have seen your store refuse a bad `x-amz-checksum-*`.

### Your SDK already sends one, and it does not help here

Recent botocore versions add a CRC32 checksum to every upload by default
(`request_checksum_calculation = when_supported`). It is computed from the
bytes **botocore is given**. If they were already damaged, it faithfully
checksums the damage, and the store accepts it (and, as above, this gateway
does not check it at all). End to end means computed
from the original, by your code, as early as possible:

```python
data = invoice(5)
md5 = base64.b64encode(hashlib.md5(data).digest()).decode()
s3.put_object(Bucket=bucket, Key=key, Body=data, ContentMD5=md5,
              Metadata={"sha256": hashlib.sha256(data).hexdigest()})
```

### Verifying on the way back

Bytes can also go bad at rest or on the way back, or be overwritten by a buggy
job. The ETag does not help: it is the MD5 of the content only for single-part
unencrypted uploads (multipart objects have `-N` ETags, encrypted ones random
ones). Keeping your own SHA-256 in the object's user metadata (`x-amz-meta-sha256`)
gives every reader something to verify against, on any store.

### The task

`wire.py` (read-only, next to your program) is the path from the scanner to
the store; it damages one byte of invoice 0007. The bucket already holds
invoices 0003 and 0004, each with a `sha256` in its metadata.

1. Upload invoices 0005 to 0008 with a `Content-MD5` the store can check, and
   their SHA-256 (hex) as user metadata `sha256`, both computed from the
   original bytes. Report a refused upload with its error code, and carry on.
2. Read back every object under `invoices/` and print `ok <key>` or
   `corrupt <key>`, comparing its content with its `sha256` metadata.
