---
title: Limits and choices for moving data
summary: Part limits, transfer settings, copies and retries, as they behave on this store and in boto3.
kind: quiz
minutes: 5
stage: judgment
concepts: [multipart-upload, transfer-manager, server-side-copy, retries-backoff, etags]
assumes: [Multipart uploads by hand]
sources:
- "target/boto3/s3/transfer.py#TransferConfig"
- "target/botocore/config.py#Config"
- "target/botocore/data/s3/service-2.json#UploadPartCopy"
- "target/botocore/data/s3/service-2.json#CompleteMultipartUpload"
hints:
- Each question names the setting or the operation involved; think about what it counts, or when it is checked.
- The lessons in this track measured several of these on this gateway.
quiz:
  questions:
  - id: small-part
    prompt: |
      A multipart upload sends part 1 with 1 MiB and part 2 with 1 MiB, then
      calls `CompleteMultipartUpload`. What happens?
    options:
    - {id: part1, label: "UploadPart 1 is refused with `EntityTooSmall`; nothing is stored"}
    - {id: complete, label: "Both parts are stored; the complete is refused with `EntityTooSmall`"}
    - {id: works, label: "It works: only the last part has a size rule, and 1 MiB is allowed"}
    - {id: merged, label: "The gateway merges the two parts into one 2 MiB part and completes"}
    answer: complete
    explanation: "The 5 MiB minimum applies to every part except the last, and the store can only tell which part is last when you complete. So small parts are accepted and stored, and the upload fails at the end, after every byte was sent. The upload then stays open, with its parts stored, until someone aborts it."
  - id: chunks
    prompt: |
      `upload_file` sends a 900 GiB backup with
      `TransferConfig(multipart_chunksize=8 * 1024 * 1024)`. At 8 MiB per
      part that would be 115,200 parts. What does the transfer manager do?
    options:
    - {id: fail, label: "Uploads 10,000 parts, then fails when the store refuses part 10,001"}
    - {id: double, label: "Doubles the part size until the file fits in 10,000 parts: 128 MiB here"}
    - {id: single, label: "Falls back to a single PutObject, since multipart cannot hold the file"}
    - {id: refuse, label: "Refuses to start, with a ValueError naming the 10,000-part limit"}
    answer: double
    explanation: "s3transfer's ChunksizeAdjuster doubles the chunk size while the part count would exceed 10,000 (8, 16, 32, 64, then 128 MiB: 7,200 parts). The setting is a preference, not a promise. Code that uploads parts by hand has to do this arithmetic itself."
  - id: attempts
    prompt: |
      A client is built with
      `Config(retries={"mode": "standard", "max_attempts": 3})`, and every
      request it sends is answered `503 SlowDown`. How many times does it send
      one PutObject before raising the error?
    input: text
    answer: "4"
    accept: ["four", "4 times", "4 attempts"]
    explanation: "In botocore's `Config`, `max_attempts` counts retries after the first attempt, so 3 means up to 4 requests. `total_max_attempts` counts every attempt, the first included, and is what `AWS_MAX_ATTEMPTS` and the config file's `max_attempts` mean. Mixing the two up is how a client meant to fail fast ends up never retrying, or the reverse."
  - id: big-copy
    prompt: |
      You need a copy of a 12 GB object under a new key in the same bucket on
      AWS S3, and the program runs on a laptop at home. Which approach fits?
    options:
    - {id: copyobject, label: "One `copy_object` call: it runs inside the store, whatever the size"}
    - {id: download, label: "Download the object and upload it again with `upload_file`"}
    - {id: partcopy, label: "A multipart upload whose parts are `UploadPartCopy` ranges of the source"}
    - {id: presign, label: "A presigned GET URL for the source passed to `put_object`"}
    answer: partcopy
    explanation: "CopyObject is limited to 5 GB on AWS. Above that, a multipart upload copies the source range by range with UploadPartCopy, still inside the store, so nothing crosses the laptop's connection. boto3's `s3.copy(...)` does this for you above its multipart threshold."
  - id: etag-check
    prompt: |
      An integrity job compares each object's ETag with the MD5 of the local
      file it came from. Files under 8 MiB always match. Every larger file,
      uploaded with `upload_file` and default settings, is reported as
      corrupt. What is going on?
    options:
    - {id: corrupt, label: "Large uploads really are damaged; the transfer manager loses bytes"}
    - {id: multipart, label: "Above 8 MiB the upload is multipart, whose ETag is not the content's MD5"}
    - {id: encoding, label: "The store returns large ETags base64-encoded instead of hex"}
    - {id: crc, label: "botocore replaces the ETag with its CRC32 checksum on large uploads"}
    answer: multipart
    explanation: "8 MiB is the transfer manager's default multipart threshold. A multipart object's ETag is the MD5 of the parts' MD5s with `-<parts>` appended (a three-part object ends in `-3`). Verify with a hash you computed and stored yourself, such as a `sha256` metadata value."
  - id: slowdown
    prompt: |
      A bulk loader with 64 threads sees about 1 in 5 PutObject requests
      answered `503 SlowDown`. Which change helps the loader and the store?
    options:
    - {id: backoff, label: "Retry with exponential backoff and jitter, and let the client slow down"}
    - {id: immediate, label: "Retry each 503 immediately, so no time is lost waiting"}
    - {id: threads, label: "Raise the thread count so more requests get through per second"}
    - {id: skip, label: "Log each 503 and skip the object; a later run picks it up"}
    answer: backoff
    explanation: "SlowDown asks the client to reduce its rate. Backoff with jitter spreads the retries out; botocore's `standard` mode does that, and `adaptive` also limits the client's own send rate while it is throttled. Immediate retries and more threads add load exactly when the store is shedding it."
---

Moving gigabytes of data reliably means knowing where S3's hard limits and SDK
defaults actually kick in—before a nightly backup fails at the last part or a
loader drops records under throttling.

Work through these six scenarios covering multipart part rules, transfer
manager sizing, retry counters, server-side copies, and what an ETag can and
cannot verify.
