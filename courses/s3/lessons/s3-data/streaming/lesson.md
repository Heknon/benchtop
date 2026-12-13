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

A nightly job totals the month's sales export, a 52 MiB CSV. It runs fine for
a year. Then the file grows, the job moves into a container with a 128 MiB
memory limit, and it starts crashing with `MemoryError` (or getting killed by
the kernel OOM killer with no Python traceback at all). The culprit is two
innocent-looking lines:

```python
text = s3.get_object(Bucket=bucket, Key=key)["Body"].read().decode()
for line in text.splitlines():
    ...
```

Each step makes another full copy in RAM. `read()` loads all 52 MiB as `bytes`,
`decode()` allocates a second copy as a Python `str`, and `splitlines()` builds
a list of millions of individual string objects, each carrying ~50 bytes of
Python object overhead. For a 52 MiB CSV, peak memory climbs from 84 MiB to
151 MiB after `read()`, 183 MiB after `decode()`, and **313 MiB** after
`splitlines()`. Streamed line by line, peak memory stays flat at 84 MiB no
matter how large the file grows.

## The response body is a stream

`get_object` returns as soon as the store sends the HTTP headers. `r["Body"]`
is a `StreamingBody` wrapping the live socket: bytes arrive only as you read
them, and once a line is processed, Python can immediately reuse that memory.

| Method | What it yields |
|---|---|
| `body.read()` | the entire object into memory at once |
| `body.read(65536)` | up to 64 KiB of bytes per call (`b""` at EOF) |
| `body.iter_chunks(65536)` | chunks of up to 64 KiB of bytes |
| `body.iter_lines(chunk_size=65536)` | one line at a time as `bytes`, without the trailing newline |

```python
lines = body.iter_lines(chunk_size=64 * 1024)
header = next(lines)  # skip the CSV header row
for line in lines:
    order_id, store, amount = line.decode().split(",")
```

For CSVs with quoted fields or embedded commas, wrap the stream for Python's
`csv` module instead: `csv.reader(codecs.getreader("utf-8")(body))` also parses
incrementally. If you stop reading a stream early (before EOF), call
`body.close()` so the underlying connection can be released cleanly.

## Common traps

- **Writing `for chunk in body:` expecting lines.** Unlike a text file,
  iterating over a `StreamingBody` directly yields raw 1 KiB chunks, slicing
  lines in half and producing corrupted rows. Use `body.iter_lines()`.
- **Accumulating rows in memory anyway.** Appending every row to a list or
  loading the whole CSV into a DataFrame defeats streaming. Keep only running
  counters and totals.
- **Downloading to disk first.** That avoids RAM spikes when you have spare
  disk and need multiple passes, but it adds disk I/O and delays processing
  until the entire file finishes downloading.

## The task

This run enforces a 128 MiB memory limit on your process. `salesdata.py`
(read-only, next to your program) seeds the 52 MiB export. The starter tries to
compute the row count, total cents, and highest-grossing store by loading the
entire file at once, hitting `MemoryError`. Rewrite it to compute the exact
same totals by streaming the response body line by line.
