---
title: Content type and metadata
summary: Store objects with the right Content-Type and user metadata, and fix objects already stored wrong by copying them onto themselves.
kind: code
minutes: 6
stage: options
sources:
- "target/botocore/data/s3/service-2.json#CopyObject"
- "target/botocore/data/s3/service-2.json#MetadataDirective"
concepts: [metadata]
assumes: [Your first object]
runtime: {timeout: 30}
s3:
  buckets:
  - name: data
    objects:
    - {key: site/index.html, body: "<!doctype html><html><body><h1>Docshare</h1></body></html>", content_type: application/octet-stream, metadata: {build: "1842", team: web}}
    - {key: site/about.html, body: "<!doctype html><html><body><h1>About us</h1></body></html>", content_type: application/octet-stream, metadata: {build: "1842", team: web}}
    - {key: site/pricing.html, body: "<!doctype html><html><body><h1>Pricing</h1></body></html>", content_type: application/octet-stream, metadata: {build: "1842", team: web}}
checks:
- id: csv-type
  type: objects
  title: "`reports/2026-11.csv` is stored as `text/csv`"
  keys: [reports/2026-11.csv]
  where: {content_type: text/csv}
  pass: "`reports/2026-11.csv` reads back as `text/csv`."
  hint: Without a Content-Type, the store records `binary/octet-stream`. The SDK does not guess it from the key.
- id: csv-meta
  type: objects
  title: "`reports/2026-11.csv` carries `owner=billing` and `source=nightly-export`"
  keys: [reports/2026-11.csv]
  where: {metadata: {owner: billing, source: nightly-export}}
  pass: "`reports/2026-11.csv` has `x-amz-meta-owner` and `x-amz-meta-source`."
  hint: "User metadata is a dict of strings, sent as `x-amz-meta-<name>` headers."
- id: pages-type
  type: objects
  title: The three pages under `site/` are served as `text/html`
  prefix: site/
  all: true
  where: {content_type: text/html}
  count: 3
  pass: All three pages read back as `text/html`.
  hint: An object's headers can't be edited. A copy of the object onto itself, with new headers, replaces them.
- id: pages-kept
  type: objects
  title: The pages keep their user metadata and their content
  prefix: site/
  all: true
  where: {metadata: {build: "1842", team: web}, body_contains: "</html>"}
  count: 3
  pass: "All three pages still have `build=1842`, `team=web` and their HTML."
  hint: "`MetadataDirective='REPLACE'` replaces *all* user metadata with what the request sends, which may be nothing."
- id: copied
  type: requests
  title: The pages were fixed by copies on the server
  op: CopyObject
  key_prefix: site/
  status: 200
  count: {min: 3}
  label: successful CopyObject
  pass: Each page was copied onto itself inside the store.
  hint: "`copy_object` with the same bucket and key as source and destination."
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "`put_object(..., ContentType='text/csv', Metadata={'owner': 'billing'})`."
- "Copying an object onto itself is refused unless something changes: `MetadataDirective='REPLACE'` says the request brings new headers."
- "`head_object` returns the current `Metadata` dict; send it back in the copy."
---

Upload an HTML page with `put_object` and open its URL in a browser: the
browser downloads a file instead of showing the page. Nothing is wrong with
the bytes. The store answers every GET with the **Content-Type** it recorded
at upload, and you did not send one, so it recorded a generic type. boto3 does
not guess types from file names (the `aws s3 cp` command does). On this store,
a `put_object` without a type is served as `binary/octet-stream`.

### What an object carries besides its bytes

| Header | Set by | Used for |
|---|---|---|
| `Content-Type` | you, at upload | how browsers and clients treat the body |
| `Cache-Control`, `Content-Disposition`, `Content-Encoding` | you, at upload | caching, "save as" names, compression |
| `x-amz-meta-<name>` | you, at upload | your own key-value pairs: owner, source, checksum |
| `ETag`, `Last-Modified`, `Content-Length` | the store | identity of the content, time, size |

**User metadata** is a small set of string pairs stored with the object and
returned on every GET and HEAD. boto3 takes a dict and sends each pair as an
`x-amz-meta-<name>` header. Names come back lowercase (`Owner` reads back as
`owner` on this store), values must be plain text, and the whole set is
limited to 2 KB on AWS. Use it for facts about the object; it is not
searchable, so it cannot replace an index.

```python
s3.put_object(Bucket=bucket, Key="exports/users.json", Body=data,
              ContentType="application/json",
              Metadata={"owner": "accounts", "schema": "v3"})
```

### Metadata can't be edited

Headers and metadata are written with the object and fixed afterwards, like
the bytes. To change them you write the object again. You don't have to
upload it again: **CopyObject** copies an object inside the store, and the
source and destination may be the same key. The store refuses a copy onto
itself that changes nothing, so you also say that the request brings new
headers:

```python
s3.copy_object(Bucket=bucket, Key=key,
               CopySource={"Bucket": bucket, "Key": key},
               MetadataDirective="REPLACE",
               ContentType="application/json",
               Metadata={...})
```

`MetadataDirective` is `COPY` (the default: keep the source's headers) or
`REPLACE` (use only the headers in this request). Measured on this store:

- a copy onto itself with a new `ContentType` and no directive answered
  `400 InvalidRequest`, "trying to copy an object to itself without changing
  the object's metadata";
- with `REPLACE` and only a `ContentType`, the copy succeeded, and the
  object's user metadata was gone: `{}`;
- the ETag did not change, because the bytes did not change.

In a versioned bucket the copy is a new version, like any other write.

### The task

1. Upload `reports/2026-11.csv` (the starter has the body) as `text/csv`, with
   user metadata `owner=billing` and `source=nightly-export`.
2. The three pages under `site/` were stored as `application/octet-stream`.
   Make the store serve them as `text/html`, without uploading their bytes
   again, and keep the `build` and `team` metadata they already have.

The checker reads every object's headers back from the store and its body.

### Common traps

- **`REPLACE` with only the header you wanted to change.** Every other user
  metadata key is dropped. Read the current metadata with `head_object` first
  and send it back.
- **`COPY` (or no directive) with a new `ContentType`.** The store refuses a
  copy onto itself that keeps everything.
- **Downloading and uploading again.** It works, at the cost of moving every
  byte twice; for a 5 GB video that is the difference between milliseconds and
  minutes.
