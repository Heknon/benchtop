---
title: Processing without loading it all
summary: Total a 52 MiB CSV line by line from the response stream, in a process allowed 128 MiB of memory.
kind: code
minutes: 7
stage: failure
sources:
- "target/botocore/data/s3/service-2.json#GetObjectOutput"
- "lessons/s3-data/streaming/salesdata.py#publish"
concepts: [streaming]
assumes: [Reading part of an object]
runtime: {timeout: 60, memory_mb: 128}
s3:
  buckets:
  - name: data
checks:
- id: totals
  type: output
  title: The printed totals match the export (2,200,000 rows)
  json: {rows: 2200000, total_cents: 27660894415, top_store: berlin-01}
  fail: The printed JSON does not match the export's rows, total or top store. A line cut in two counts as two wrong rows.
  hint: Print one JSON object with `rows`, `total_cents` and `top_store` on the last line.
- id: read-all
  type: requests
  title: The whole export was read from the store
  op: GetObject
  bytes_out: {gte: 54637384}
  label: GetObject
  fail: Your GET requests brought back less than the export's 54,637,384 bytes. The totals have to come from the object.
- id: exit
  type: exit
  title: The program finished within the 128 MiB memory limit
  hint: A MemoryError means something held the whole export at once. Where does the program keep what it has read?
hints:
- "`get_object(...)['Body']` is a stream: nothing is downloaded until you read from it, and you can read it a piece at a time."
- "`body.iter_lines()` yields one line at a time (as bytes, without the newline), reading the stream in chunks underneath."
- "Iterating over the body itself (`for x in body`) yields fixed-size chunks, not lines."
---

A nightly job totals the month's sales export, a 52 MiB CSV. It worked for
a year. Then the export grew, the job moved to a container with a memory
limit, and it started dying with `MemoryError` (or being killed by the
kernel's OOM killer, with no Python traceback at all). The code never
changed:

```python
text = s3.get_object(Bucket=bucket, Key=key)["Body"].read().decode()
for line in text.splitlines():
    ...
```

Each step makes another full copy. `read()` holds the whole body as bytes;
`decode()` makes a string of the same size; `splitlines()` makes a list with
one string object per line, each with about 50 bytes of overhead. In this lab,
the program's peak address space was 84 MiB with boto3 loaded and the export
published, 151 MiB after `read()`, 183 MiB after `decode()` and 313 MiB at
`splitlines()`: for a 52 MiB file. Read line by line, the peak stayed at
84 MiB. With `read()`, memory grows with the object,
and objects grow.

### The body is a stream

`get_object` returns as soon as the store has sent the headers. `Body` is a
`StreamingBody` wrapped around the open connection: bytes arrive as you read
them, and what you have processed can be dropped. Read it in pieces and the
memory you need depends on the piece, not on the object.

| Call | Yields |
|---|---|
| `body.read()` | everything, at once |
| `body.read(65536)` | up to 64 KiB per call; `b""` at the end |
| `body.iter_chunks(65536)` | chunks of up to 64 KiB |
| `body.iter_lines()` | one line at a time, as bytes, without the line ending |

```python
for line in body.iter_lines(chunk_size=64 * 1024):
    order_id, store, amount = line.decode().split(",")
```

For CSV with quoted fields, wrap the stream for the `csv` module instead:
`csv.reader(codecs.getreader("utf-8")(body))` reads it incrementally too.

### Common traps

- **`for chunk in body`** looks like iterating over lines, as it would for a
  file opened in text mode. It yields 1 KiB chunks: a line split across two
  chunks becomes two broken rows.
- **Keeping everything anyway.** Appending every row to a list, or building a
  DataFrame of the whole file, holds it all again. Keep only the running
  aggregates.
- **Downloading to disk first** works when there is disk to spare and you need
  the file more than once, but it trades memory for disk and doubles the time
  before the first row is processed.

### The task

This run's memory limit is 128 MiB (`runtime.memory_mb`, enforced as a limit
on the process's address space). `salesdata.py` (read-only, next to your
program) publishes the export. The starter computes the number of rows, the
total in cents and the store with the highest total, and dies with
`MemoryError`. Compute the same numbers from the response stream, one line at
a time.
