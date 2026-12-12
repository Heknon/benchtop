---
title: Reading part of an object
summary: Fetch a 4 MiB log's header and last three records with Range requests, and download 160 bytes instead of all of it.
kind: code
minutes: 6
stage: options
sources:
- "target/botocore/data/s3/service-2.json#Range"
- "target/botocore/data/s3/service-2.json#ContentRange"
- "lessons/s3-data/ranged-reads/sensorlog.py#build"
concepts: [ranged-gets]
assumes: [Your first object]
runtime: {timeout: 30}
s3:
  buckets:
  - name: data
checks:
- id: header
  type: output
  title: The station and record count from the header are printed
  regex: '(?m)^station north-7\s*$[\s\S]*^records 131072\s*$'
  fail: The output should have a line `station <name>` and a line `records <count>` with the values in the log's header.
- id: last-records
  type: output
  title: The last three records are printed, in order
  regex: '00131069,1797966050,-6\.03[\s\S]*00131070,1797966065,-6\.35[\s\S]*00131071,1797966080,-6\.18'
  fail: The output does not hold the log's last three records, in order. If a record is cut or shifted, count the bytes your range covers.
  hint: Range ends are inclusive.
- id: ranged
  type: requests
  title: The log was read with ranged GETs
  op: GetObject
  ranged: true
  count: {min: 1}
  label: ranged GetObject
- id: no-full
  type: requests
  title: No GET downloaded the whole log
  op: GetObject
  ranged: false
  count: {max: 0}
  label: GetObject without a Range
- id: bytes
  type: requests
  title: Under 5% of the log's 4,194,368 bytes came back from the store
  op: GetObject
  bytes_out: {lt: 209718}
  label: GetObject
  hint: Two small ranges are enough. How many bytes is the header, and how many are three records?
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "`get_object(..., Range='bytes=0-99')` returns the first 100 bytes, with status 206 Partial Content."
- "`Range='bytes=-N'` returns the last N bytes, without knowing the object's size."
- "The header is `HEADER_SIZE` bytes and each record `RECORD_SIZE` bytes; both are in `sensorlog.py`."
---

The station's sensor log is a 4 MiB object: a 64-byte header, then 131,072
fixed-width readings. A dashboard needs two things from it: who wrote it (the
header) and the latest readings (the end). The obvious code downloads all of
it, slices off 160 bytes and throws away the rest. One dashboard refresh moves
4 MiB; a hundred clients refreshing every minute move about 23 GiB an hour, and with
a cloud store you pay for every byte that leaves it.

HTTP has a better answer, and every S3 store supports it: a **Range**
request asks for some bytes of the object only. The store answers
`206 Partial Content` with exactly those bytes and a `Content-Range` header
that says which part of how much you got.

```python
r = s3.get_object(Bucket=bucket, Key=key, Range="bytes=0-63")
r["Body"].read()        # 64 bytes
r["ContentRange"]       # 'bytes 0-63/4194368'
```

| Range | Bytes returned |
|---|---|
| `bytes=0-63` | the first 64 (positions 0 to 63: **both ends included**) |
| `bytes=1000-` | from position 1000 to the end |
| `bytes=-96` | the last 96 (a **suffix range**; no need to know the size) |

A range that ends past the object's end is cut short to what exists; one
that starts past the end gets `416` with the error code `InvalidRange`. S3
serves one range per request: AWS documents that it does not support several
ranges in one header, and this gateway, asked for `bytes=0-9,20-29`, quietly
returned the first 10 bytes only. Make one request per range.

Ranges are what make object formats like Parquet, ZIP and indexed video work
over S3: readers fetch a footer or index first, then only the pieces it points
to. Fixed-width records, as here, are the simplest case: record `n` starts at
`HEADER_SIZE + n * RECORD_SIZE`.

### The task

`sensorlog.py` (read-only, next to your program) publishes the log and
describes its layout. The starter downloads the whole log and prints the
header's `station` and `records` fields and the last three records. Keep the
output the same, but read only the bytes you need.

The checks compare your output with the log, and add up the bytes your GET
requests brought back.
