---
title: Browser uploads with a POST policy
summary: Let the web app's users upload photos straight from the browser, within a size range, under one prefix, as images only.
kind: code
minutes: 8
stage: failure
sources:
- "target/botocore/signers.py#generate_presigned_post"
- "target/botocore/data/s3/service-2.json#PutBucketCors"
concepts: [presigned-post, cors]
assumes: [Presigned uploads]
runtime: {timeout: 30}
s3:
  buckets:
  - name: data
checks:
- id: post-ok
  type: post_policy
  title: A 20 KB JPEG under `uploads/` is accepted
  attempts:
  - {key: uploads/photo-1.jpg, size: 20000, content_type: image/jpeg, expect: ok}
  hint: Print the dict `generate_presigned_post` returns as JSON on one line. The form sends `key` and `Content-Type` fields chosen by the browser.
- id: post-stored
  type: objects
  title: The upload landed as `uploads/photo-1.jpg`
  keys: [uploads/photo-1.jpg]
  where: {content_type: image/jpeg, size: 20000}
- id: too-big
  type: post_policy
  title: A 2 MB upload is refused
  attempts:
  - {key: uploads/photo-2.jpg, size: 2000000, content_type: image/jpeg, expect: deny}
  hint: A condition can bound the size of the file field.
- id: outside-prefix
  type: post_policy
  title: An upload outside `uploads/` is refused
  attempts:
  - {key: index.html, size: 2000, content_type: image/jpeg, expect: deny, fail: "A POST with the key `index.html` was accepted: the form lets a browser write anywhere in the bucket."}
- id: wrong-type
  type: post_policy
  title: An upload that is not an image is refused
  attempts:
  - {key: uploads/page.html, size: 2000, content_type: text/html, expect: deny}
  hint: The browser chooses the `Content-Type` field. A condition can require it to start with a fixed string.
- id: cors-app
  type: cors
  title: The web app's origin may POST from the browser
  attempts:
  - {origin: "https://app.docshare.test", method: POST, key: uploads/photo-3.jpg, expect: allow}
  hint: Browsers send a preflight `OPTIONS` request first; the bucket's CORS rules answer it.
- id: cors-other
  type: cors
  title: Other origins may not
  attempts:
  - {origin: "https://evil.test", method: POST, key: uploads/photo-3.jpg, expect: deny}
  hint: "`AllowedOrigins: ['*']` lets any web page drive uploads with your users' forms."
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "`s3.generate_presigned_post(Bucket=..., Key='uploads/${filename}', Conditions=[...], ExpiresIn=...)`; print `json.dumps(post)` on one line."
- "Use `['content-length-range', min_bytes, max_bytes]` for size bounds and `['starts-with', '$<field>', '<prefix>']` for both `$key` and `$Content-Type`."
- "Attach CORS with `s3.put_bucket_cors(Bucket=..., CORSConfiguration={'CORSRules': [...]})` allowing only `https://app.docshare.test` and method `POST`."
---

A web app lets users upload photos straight from their browser to object
storage. Unlike a presigned `PUT` (which cannot enforce a size range cleanly),
S3 supports **`multipart/form-data` POST uploads** governed by a signed **POST
policy**—a JSON document that lets you constrain file size, key prefix, and
`Content-Type` all at once:

```text
1. Browser --get form-----> App server (signs POST policy)
2. Browser --OPTIONS------> Object store (checks CORS)
3. Browser --POST + file--> Object store (checks policy)
```

## Signing a POST policy

```python
post = s3.generate_presigned_post(
    Bucket=bucket,
    Key="invoices/${filename}",
    Conditions=[
        ["content-length-range", 1, 5_000_000],
        ["starts-with", "$Content-Type", "application/pdf"],
    ],
    ExpiresIn=300,
)
```

`generate_presigned_post` returns `{"url": ..., "fields": {...}}`. Your server
hands that JSON to the browser, which builds a `multipart/form-data` form with
every signed field plus `Content-Type` and `file` (last) and posts directly to
`url`. The store verifies the signature and checks every condition:

| Condition | Meaning |
|---|---|
| `{"key": "invoices/a.pdf"}` or `["eq", "$key", ...]` | field must match this exact value |
| `["starts-with", "$key", "invoices/"]` | field must start with this prefix (`""` allows any value) |
| `["content-length-range", 1, 5000000]` | uploaded file must be between 1 and 5,000,000 bytes |

Two details catch almost everyone:

- `${filename}` is a placeholder replaced by the browser's filename; `boto3`
  automatically adds a `starts-with` condition for the prefix before it.
- **Every form field the browser sends must be covered by a condition.** If the
  browser sends `Content-Type` and your policy omits it, the store rejects the
  upload with `403 AccessDenied`. (Oversized files fail with `400`.)

## Allowing the browser with CORS

Because the web page runs on `https://app.docshare.test` while the object store
is on a different origin, the browser sends a **CORS preflight** (`OPTIONS`)
before posting the form. Configure a CORS rule on the bucket so the store
permits `POST` from your app's origin and rejects other sites:

```python
s3.put_bucket_cors(
    Bucket=bucket,
    CORSConfiguration={
        "CORSRules": [{
            "AllowedOrigins": ["https://app.example.test"],
            "AllowedMethods": ["POST"],
            "AllowedHeaders": ["*"],
        }]
    },
)
```

Remember: CORS only governs browsers—a script using `curl` ignores CORS
headers completely. That is why the signed POST policy must enforce all
security rules on its own.

## Common traps

- **Omitting `content-length-range`.** Without it, the form happily accepts a
  multi-gigabyte upload.
- **Using `["starts-with", "$Content-Type", ""]`.** An empty string satisfies
  the "field must be covered" rule while letting anyone upload `text/html`.
- **Setting `AllowedOrigins: ["*"]`.** Any website on the internet can then
  submit cross-origin forms against your bucket.

## The task

The starter prints a permissive demo POST form. Tighten it so that:

1. Files must be between **1 byte and 1 MiB** (`1_048_576` bytes).
2. Keys must live under `uploads/`.
3. `Content-Type` must start with `image/`.
4. The bucket's CORS configuration allows `POST` from
   `https://app.docshare.test` and no other origin.

Print the dict returned by `generate_presigned_post` as JSON on one line. The
checker simulates browser uploads (a valid JPEG, a 2 MB file, a key outside
`uploads/`, an HTML file) and sends CORS preflights from both allowed and
disallowed origins.
