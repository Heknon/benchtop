---
title: The transfer manager
summary: Let boto3's upload_file and download_file split, parallelise and reassemble a 25 MiB file, tuned with a TransferConfig.
kind: code
minutes: 7
stage: options
sources:
- "target/boto3/s3/transfer.py#TransferConfig"
- "target/boto3/s3/inject.py#upload_file"
- "target/boto3/s3/inject.py#download_file"
concepts: [transfer-manager, parallelism]
assumes: [Multipart uploads by hand]
runtime: {timeout: 60}
s3:
  buckets:
  - name: data
checks:
- id: stored
  type: objects
  title: "`exports/export.bin` is stored, 25 MiB (26,214,400 bytes)"
  keys: [exports/export.bin]
  where: {size: 26214400}
- id: parts
  type: requests
  title: The upload went in 5 MiB parts (five UploadPart requests)
  op: UploadPart
  status: 200
  count: 5
  label: successful UploadPart
  hint: The number of parts is the file size divided by the part size. Which TransferConfig setting is the part size, and which decides whether parts are used at all?
- id: parallel-up
  type: requests
  title: At least two parts were in flight at once
  op: UploadPart
  concurrency: {gte: 2}
  label: UploadPart
  hint: The transfer manager uses a thread pool unless it is told not to.
- id: ranged-down
  type: requests
  title: The download used ranged GETs, at least two in flight at once
  op: GetObject
  ranged: true
  count: {min: 2}
  concurrency: {gte: 2}
  label: ranged GetObject
  hint: download_file takes the same Config as upload_file, and splits the object into ranges above the same threshold.
- id: hash
  type: output
  title: The downloaded file's SHA-256 is printed and matches the original
  regex: 'cabada5bd7aff04fcccd5ecce9001847bed269f4ffa5a22a46c36a21e1895e7f'
  fail: No line of output carries the SHA-256 of the original 25 MiB file. Hash the downloaded copy, all of it.
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "`TransferConfig` has `multipart_threshold` (when to switch to parts), `multipart_chunksize` (the part size) and `max_concurrency` (threads)."
- "`use_threads=False` makes every transfer run in the calling thread, one request at a time, whatever `max_concurrency` says."
- "Pass the same config as `Config=` to both `upload_file` and `download_file`."
---

Hand-rolling a multipart uploader and a parallel ranged downloader means
maintaining thread pools, per-part retries, abort-on-failure handlers, and
offset reassembly in every service. `boto3` ships all of that in its **transfer
manager**, which powers `upload_file`, `download_file`, `upload_fileobj`,
`download_fileobj`, and `copy`.

```python
from boto3.s3.transfer import TransferConfig

MB = 1024 * 1024
config = TransferConfig(
    multipart_threshold=8 * MB,
    multipart_chunksize=8 * MB,
    max_concurrency=10,
)
s3.upload_file("export.bin", bucket, "exports/export.bin", Config=config)
s3.download_file(bucket, "exports/export.bin", "copy.bin", Config=config)
```

Notice the notorious argument-order difference between the two calls:
`upload_file(Filename, Bucket, Key)` puts the local file first, while
`download_file(Bucket, Key, Filename)` puts it last.

## How `TransferConfig` controls transfers

When a file is larger than `multipart_threshold`, the transfer manager splits
it automatically:

- **Uploads** switch to `CreateMultipartUpload`, parallel `UploadPart` calls
  of size `multipart_chunksize`, `CompleteMultipartUpload`, and automatic
  `AbortMultipartUpload` if a part fails permanently.
- **Downloads** switch to parallel ranged `GetObject` calls, writing each
  chunk directly to its byte offset in the local file.
- **Below the threshold**, both fall back to a single `PutObject` or
  `GetObject`.

| Setting | Default | What it controls |
|---|---|---|
| `multipart_threshold` | 8 MiB | size above which parts and ranges are used |
| `multipart_chunksize` | 8 MiB | size of each part or range |
| `max_concurrency` | 10 | worker threads for a single transfer |
| `use_threads` | `True` | `False` disables concurrency completely, regardless of `max_concurrency` |
| `num_download_attempts` | 5 | retries if a download stream breaks mid-transfer |

## Choosing the numbers

- **Part size and the 10,000-part limit.** Smaller parts (like 8 MiB) waste
  less work when a flaky link drops a part; larger parts mean fewer requests.
  Because S3 caps multipart uploads at 10,000 parts, the transfer manager's
  `ChunksizeAdjuster` automatically **doubles** `multipart_chunksize` (8 → 16 →
  32 → 64 → 128 MiB, and so on) whenever a file would otherwise exceed 10,000
  parts. Your chunk size is a preference, not a hard promise.
- **Concurrency and connection pools.** Raising `max_concurrency` above
  `botocore`'s default connection pool (`max_pool_connections=10`) makes extra
  threads wait and triggers `Connection pool is full` warnings—raise both
  together if you tune higher.
- **Memory.** Each active upload thread buffers one chunk in RAM, so peak
  buffer memory is roughly `max_concurrency × multipart_chunksize`.

## The task

The starter uploads a 25 MiB export and downloads it back using a
`TransferConfig` someone simplified to single-threaded single-part transfers.
Update the configuration so the file uploads in **5 MiB parts** (S3's minimum
part size) with **multiple parts in flight concurrently**, and downloads back
via parallel ranged `GetObject` requests. Print the SHA-256 of the downloaded
file.

The checks verify the hash, count the parts and ranged downloads in the request
list, and confirm that transfers overlapped in time.
