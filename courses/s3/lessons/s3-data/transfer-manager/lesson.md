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

Writing multipart uploads by hand is worth doing once. In real code you want
the same thing with retries per part, several parts in flight, and the same
for downloads, without writing a thread pool. boto3 ships one: the **transfer
manager** behind `upload_file`, `download_file`, `upload_fileobj`,
`download_fileobj` and `copy`.

```python
from boto3.s3.transfer import TransferConfig

config = TransferConfig(multipart_threshold=8 * MB,
                        multipart_chunksize=8 * MB,
                        max_concurrency=10)
s3.upload_file("export.bin", bucket, "exports/export.bin", Config=config)
s3.download_file(bucket, "exports/export.bin", "copy.bin", Config=config)
```

Above the **threshold**, an upload becomes a multipart upload: create, one
`UploadPart` per **chunk**, complete (and an abort if a part fails for good). A
download of an object above the threshold becomes several GETs with a `Range`
header, one per chunk, written into the right place in the file. Below it,
each is a single `PutObject` or `GetObject`.

| Setting | Default | What it decides |
|---|---|---|
| `multipart_threshold` | 8 MiB | the size from which parts and ranges are used |
| `multipart_chunksize` | 8 MiB | the size of each part or range |
| `max_concurrency` | 10 | threads making requests for one transfer |
| `use_threads` | True | `False`: everything in the calling thread, one request at a time |
| `num_download_attempts` | 5 | retries of a download whose body failed midway |

### Choosing the numbers

- **Part size** trades requests for resilience. A failed part is sent again
  whole: 8 MiB parts waste little on a flaky link; 512 MiB parts waste a lot.
  But there are at most 10,000 parts, so a 1 TB object needs parts of at
  least 100 MiB. The transfer manager raises the chunk size by itself when a
  file would need more than 10,000 parts.
- **Concurrency** helps until something else is the limit: your uplink, the
  gateway, or botocore's connection pool (`max_pool_connections`, 10 by
  default). More threads than pooled connections gives `Connection pool is
  full` warnings and no extra speed.
- **Memory:** each thread holds a chunk while it sends it, so roughly
  `max_concurrency × multipart_chunksize` for an upload.

### The task

The starter uploads a 25 MiB export and downloads it again, with a
configuration someone wrote to "keep it simple". Change the configuration so
that the file goes up in **5 MiB parts** (the smallest part size S3 allows),
**several at a time**, and comes back down as parallel ranged GETs. Print the
SHA-256 of the downloaded copy.

The checks count the parts and ranges in the request list and measure how
many overlapped in time.
