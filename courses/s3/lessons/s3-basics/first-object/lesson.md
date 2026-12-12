---
title: Your first object
summary: Write an object to a bucket and read it back, with boto3 configured from the environment.
kind: code
minutes: 6
stage: happy
sources:
- "target/botocore/data/s3/service-2.json#PutObject"
- "target/botocore/data/s3/service-2.json#GetObject"
concepts: [object-model, object-crud, credentials]
assumes: [Python basics]
runtime: {timeout: 30}
s3:
  buckets:
  - name: data
checks:
- id: stored
  type: objects
  title: "`hello.txt` is in your bucket and holds `hello, object storage`"
  keys: [hello.txt]
  where: {body: "hello, object storage"}
  hint: The key is exactly `hello.txt`, and the body is exactly that text, with no newline.
- id: one-put
  type: requests
  title: Your program wrote the object with one PutObject request
  op: PutObject
  count: 1
- id: read-back
  type: requests
  title: It read the object back with GetObject
  op: GetObject
  count: {min: 1}
  hint: "`get_object` returns a dict; the bytes are in `['Body'].read()`."
- id: printed
  type: output
  title: It printed what it read
  contains: "hello, object storage"
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "`boto3.client('s3')` with no arguments reads the endpoint, keys and region from the environment the lab sets."
- "Read the bucket name from `os.environ['BUCKET']`, and pass `Body` as `bytes` (`b'...'`), not a `str`."
- "Use `put_object(Bucket=..., Key=..., Body=...)` to write and `get_object(Bucket=..., Key=...)['Body'].read()` to read the bytes back."
---

If you are used to a local filesystem, object storage can feel oddly strict at
first. You cannot `mkdir` a directory, you cannot open a file to append a line
at the end, and you cannot edit ten bytes in the middle. That simplicity is the
reason object stores scale to billions of files across thousands of disks: every
write replaces a whole blob, and every read fetches it by name.

## Buckets, keys, and objects

An object store keeps **objects** inside **buckets**:

- A **bucket** is a top-level container with a name (similar to a database or
  volume).
- A **key** is the full string name you store an object under, such as
  `hello.txt` or `notes/2026/today.txt`.
- An **object** is the raw bytes you store plus a small set of metadata
  headers.

```text
PUT /<bucket>/hello.txt  --> stores bytes under "hello.txt"
GET /<bucket>/hello.txt  <-- returns bytes + headers
```

Every S3 operation is an HTTP request. `PutObject` is a `PUT` with the object's
bytes as the request body; `GetObject` is a `GET` that streams those bytes back.
Each request is signed with your secret key using **AWS Signature Version 4**
(SigV4) so the store can verify who sent it before touching any data. An SDK
like `boto3` builds, signs, and parses these HTTP requests for you.

## Where the SDK gets its settings

Well-written S3 code does not hard-code endpoints or keys. Instead, `boto3`
reads settings in a fixed order: explicit arguments first, then environment
variables, then config files. For every run, the lab sets:

| Variable | What it is |
|---|---|
| `AWS_ENDPOINT_URL` | the store's address (here, a request recorder in front of Ceph RGW) |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | credentials for a temporary user created for this run |
| `AWS_DEFAULT_REGION` | `us-east-1`; SigV4 signatures always include a region name |
| `BUCKET` | the name of the bucket created for this run |

Because configuration lives outside your code, the same program works against
AWS S3, Ceph RGW, StorageGRID, or MinIO just by changing those environment
variables.

```python
import os
import boto3

s3 = boto3.client("s3")
bucket = os.environ["BUCKET"]

s3.put_object(Bucket=bucket, Key="notes/today.txt", Body=b"draft")
body = s3.get_object(Bucket=bucket, Key="notes/today.txt")["Body"].read()
print(body.decode("utf-8"))
```

Notice two details: `put_object` expects `bytes` (like `b"draft"`), and
`get_object` returns a dictionary whose `"Body"` is a stream you read with
`.read()` and decode to text if you want to print it cleanly.

## The task

Write a program that:

1. creates an S3 client using the environment variables,
2. writes an object with key `hello.txt` and exact body `hello, object storage`
   (no trailing newline) to the bucket named in `BUCKET`,
3. reads it back from the store and prints the text.

The checks inspect your bucket afterwards and verify the HTTP requests your
program sent.

### What to look for

Open the request list after your run. You should see two requests—one
`PutObject` and one `GetObject`—each with its HTTP status and byte count.
Writing to the same key a second time replaces the entire object; there is no
append operation.
