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
- "The bucket's name is in the `BUCKET` environment variable: `os.environ['BUCKET']`."
- "`s3.put_object(Bucket=bucket, Key='hello.txt', Body=b'...')`, then `s3.get_object(Bucket=bucket, Key='hello.txt')['Body'].read()`."
---

An object store keeps **objects** in **buckets**. An object is a blob of bytes
plus a little metadata, stored under a **key**, a string you choose. There is
no file system underneath you can walk, no directories to create first, and no
partial overwrite: you write a whole object, and you read it back whole (or a
byte range of it, later in the course).

Every operation is an HTTP request. `PutObject` is `PUT /bucket/key` with the
bytes as the body; `GetObject` is `GET /bucket/key`. Every request is signed
with your secret key (AWS Signature Version 4), and the store checks the
signature before doing anything. The SDK, boto3 here, builds and signs these
requests for you.

### Where the SDK gets its settings

You will not see a URL or a key in a well-written program. boto3 reads them
from the environment, in a fixed order: explicit arguments, then environment
variables, then config files. The lab sets these for every run:

| Variable | What it is |
|---|---|
| `AWS_ENDPOINT_URL` | the store's address (here, a request recorder in front of Ceph RGW) |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | credentials for a user created just for this run |
| `AWS_DEFAULT_REGION` | `us-east-1`; RGW accepts it, and SigV4 signatures include a region |
| `BUCKET` | a bucket the lab created for this run |

The same program runs against AWS S3, Ceph RGW, StorageGRID or MinIO by
changing only these values. That is the point of S3 as an API: vendors differ
in what they implement (you will meet the differences), not in how you talk to
them.

### The task

Write a program that:

1. creates an S3 client from the environment,
2. writes an object with key `hello.txt` and body `hello, object storage`
   to the bucket named in `BUCKET`,
3. reads it back and prints the body.

The checks read your bucket afterwards and look at the requests your program
made.

```python
import boto3

s3 = boto3.client("s3")
s3.put_object(Bucket="my-bucket", Key="notes/today.txt", Body=b"...")
data = s3.get_object(Bucket="my-bucket", Key="notes/today.txt")["Body"].read()
```

### What to notice in the results

Open the request list after your run. You will see two requests, each with an
operation name, a status and byte counts. Writing the same key again replaces
the object completely; there is no append. You will rely on that later when
you learn why concurrent writers lose updates.
