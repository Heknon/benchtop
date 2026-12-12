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

The station's sensor log is a 4 MiB binary object: a 64-byte header followed by
131,072 fixed-width readings. A dashboard only needs two pieces of it—the
station name from the header and the latest three readings at the end. Downloading
the whole object, slicing off 160 bytes, and throwing away the other 99.99% moves
4 MiB per refresh. With a hundred clients refreshing every minute, that wastes
23 GiB per hour of egress bandwidth.

## Fetching only the bytes you need

Every S3 store supports HTTP **`Range`** requests. Instead of returning the
entire object, the store responds with `206 Partial Content`, just the requested
slice, and a `Content-Range` header confirming what you received:

```text
0      63 64                             4194272  4194367
+--------+------------------------------+---------------+
| Header | 131,072 records (32 B each)  | Last 3 (96 B) |
+--------+------------------------------+---------------+
bytes=0-63                                bytes=-96
```

```python
r = s3.get_object(Bucket=bucket, Key=key, Range="bytes=0-63")
header = r["Body"].read()       # 64 bytes
print(r["ContentRange"])        # 'bytes 0-63/4194368'
```

| `Range` header | Bytes returned |
|---|---|
| `bytes=0-63` | the first 64 bytes (positions 0 through 63—**both ends inclusive**) |
| `bytes=1000-` | byte 1000 through the end of the object |
| `bytes=-96` | the last 96 bytes (a **suffix range**; no need to know the object's size) |

Keep two edge cases in mind:

- A range ending past the end of the object is clamped to the actual length,
  while a range *starting* past the end fails with `416 InvalidRange`.
- S3 only serves **one range per request**. Sending multiple comma-separated
  ranges (`bytes=0-9,20-29`) is unsupported on AWS and quietly returns only the
  first slice on this gateway. Issue one `get_object` per range instead.

Ranged reads are what make formats like Parquet, ZIP, and seekable video fast
over object storage: a reader fetches a small header or footer first, then
downloads only the specific byte ranges it needs. With fixed-width records,
record `n` starts right at `HEADER_SIZE + n * RECORD_SIZE`.

## The task

`sensorlog.py` (read-only, next to your program) seeds the log and defines
`HEADER_SIZE` and `RECORD_SIZE`. The starter downloads the entire log and
prints the header's `station` and `records` fields followed by the last three
records. Keep the exact same output, but fetch only the bytes you need with
ranged `GetObject` calls.

The checks verify your output and sum the total bytes your `GetObject` requests
transferred from the store.
