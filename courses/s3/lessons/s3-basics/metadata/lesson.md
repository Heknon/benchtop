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

Upload an HTML page with `put_object` and open its URL in a browser: instead
of rendering the page, the browser pops up a file download dialog. Nothing is
wrong with the bytes. When a client fetches an object, the store returns the
`Content-Type` recorded at upload time—and unlike the `aws s3 cp` CLI, `boto3`
never guesses types from file extensions. If you omit `ContentType`, this store
records `binary/octet-stream` (and many tools default to
`application/octet-stream`), telling the browser to treat the page as raw
binary data.

## What an object carries besides its bytes

Every object stores a small set of HTTP headers alongside its bytes:

| Header | Set by | Used for |
|---|---|---|
| `Content-Type` | you, at upload | how browsers and clients interpret the body |
| `Cache-Control`, `Content-Disposition`, `Content-Encoding` | you, at upload | caching rules, download filenames, compression |
| `x-amz-meta-<name>` | you, at upload | custom key-value pairs (owner, source, build id) |
| `ETag`, `Last-Modified`, `Content-Length` | the store | content identity, timestamp, byte size |

**User metadata** is a dictionary of short string pairs saved with the object
and returned on every `GET` and `HEAD`. `boto3` sends each entry as an
`x-amz-meta-<name>` HTTP header. Keep three constraints in mind:

- Header names are case-insensitive and come back lowercase (`Owner` reads back
  as `owner`).
- Values must be plain ASCII text, and AWS caps total user metadata at 2 KB.
- User metadata is **not searchable**—you can read it once you know the key,
  but you cannot query a bucket by metadata.

```python
s3.put_object(
    Bucket=bucket,
    Key="exports/users.json",
    Body=data,
    ContentType="application/json",
    Metadata={"owner": "accounts", "schema": "v3"},
)
```

## Updating metadata without re-uploading

Objects are immutable: you cannot edit an object's headers in place. Instead,
you use **`CopyObject`** to copy the object onto itself inside the store,
passing the new headers with `MetadataDirective="REPLACE"`.

There is one important catch: `REPLACE` discards **all** existing user metadata
and replaces it with whatever your request sends. If you only want to fix
`ContentType` while keeping existing custom metadata, you must read the current
metadata first with `head_object` and pass it back in the copy:

```python
head = s3.head_object(Bucket=bucket, Key=key)
s3.copy_object(
    Bucket=bucket,
    Key=key,
    CopySource={"Bucket": bucket, "Key": key},
    MetadataDirective="REPLACE",
    ContentType="text/html",
    Metadata=head["Metadata"],
)
```

Why both steps?

- Without `MetadataDirective="REPLACE"`, the default is `COPY`, and the store
  refuses a copy onto itself that changes nothing (`400 InvalidRequest`).
- With `REPLACE` and no `Metadata=...`, the copy succeeds—and silently wipes
  out all existing `x-amz-meta-*` keys.
- Because the bytes do not change, the object's `ETag` stays the same (though
  in a versioned bucket, the copy still creates a new version).

## The task

1. Upload `reports/2026-11.csv` (the starter already has its body) with
   `ContentType` set to `text/csv` and user metadata `owner=billing` and
   `source=nightly-export`.
2. The three HTML pages under `site/` were uploaded as
   `application/octet-stream`. Fix them so the store serves them as `text/html`
   using server-side copies, while preserving their existing `build` and `team`
   metadata.

The checker reads each object's headers and body back from the store and
verifies that the `site/` pages were updated with `CopyObject`.

## Common traps

- **Calling `REPLACE` with only the new `ContentType`.** Every existing user
  metadata key is silently wiped unless you read it with `head_object` and
  include `Metadata=...` in the copy.
- **Omitting `MetadataDirective="REPLACE"`.** Copying an object onto itself
  with the default `COPY` directive fails with `400 InvalidRequest`.
- **Downloading and re-uploading the bytes.** That works for tiny files, but
  for a 5 GB asset it turns a millisecond server-side copy into minutes of
  network transfer.
