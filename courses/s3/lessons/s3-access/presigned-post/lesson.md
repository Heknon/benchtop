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
- "`s3.generate_presigned_post(Bucket=..., Key='uploads/${filename}', Conditions=[...], ExpiresIn=...)`; print `json.dumps(post)`."
- "Conditions are a list: `['content-length-range', min, max]`, `['starts-with', '$key', 'uploads/']`, `['starts-with', '$Content-Type', 'image/']`."
- "`s3.put_bucket_cors(Bucket=..., CORSConfiguration={'CORSRules': [{'AllowedOrigins': [...], 'AllowedMethods': ['POST'], 'AllowedHeaders': ['*']}]})`."
---

The web app lets users attach photos. A presigned PUT (last lesson) needs your
server to sign one URL per file and the browser to send a raw PUT. Browsers
are built for HTML forms instead, and S3 has a form upload: a `POST` to the
bucket with `multipart/form-data` fields and the file. To keep strangers from
using your bucket as free storage, the form carries a signed **POST policy**:
a JSON document listing what an upload may look like.

```python
post = s3.generate_presigned_post(
    Bucket=bucket,
    Key="invoices/${filename}",
    Conditions=[["content-length-range", 1, 5_000_000]],
    ExpiresIn=300,
)
# {'url': 'http://store/<bucket>',
#  'fields': {'key': 'invoices/${filename}', 'x-amz-algorithm': 'AWS4-HMAC-SHA256',
#             'x-amz-credential': ..., 'x-amz-date': ..., 'policy': <base64>, 'x-amz-signature': ...}}
```

Your server sends `url` and `fields` to the page; the page builds a form with
every field, adds its own (`Content-Type`, and `file` last), and posts it
straight to the store. The store checks the signature over `policy`, then
checks every field and the file against the policy's conditions:

| Condition | Means |
|---|---|
| `{"key": "invoices/a.pdf"}` or `["eq", "$key", ...]` | the field must have exactly this value |
| `["starts-with", "$key", "invoices/"]` | the field must start with this (`""`: any value) |
| `["content-length-range", 1, 5000000]` | the file must be 1 to 5,000,000 bytes |

`${filename}` in the key is replaced by the name of the file the browser sends;
boto3 turns a key ending in `${filename}` into a `starts-with` condition on the
part before it. The rule that catches people out: **every field the form sends
must be covered by a condition**. In the lab, a form whose policy said nothing
about `Content-Type` was refused with `403 AccessDenied` as soon as the browser
sent that field. The quick fix, `["starts-with", "$Content-Type", ""]`, accepts
any type at all.

Measured on this store: an upload over the size range answered `400`, a key
outside the prefix and a type outside the condition `403`.

### CORS

The page is served from `https://app.docshare.test`; the store is another
origin. Before a script on that page may send the POST, the browser asks the
store with a **preflight** request:

```text
OPTIONS /<bucket>/uploads/photo.jpg
Origin: https://app.docshare.test
Access-Control-Request-Method: POST
```

The store answers from the bucket's **CORS configuration**, a list of rules of
allowed origins, methods and request headers. No matching rule, no
`Access-Control-Allow-Origin` in the answer, and the browser never sends the
upload (the store refused it with `403` in the lab). CORS protects users of
browsers, not the bucket: a script outside a browser ignores it, which is why
the POST policy has to hold on its own.

## Common traps

- **No `content-length-range`.** The form accepts a 2 GB upload as happily as a
  20 KB one.
- **`starts-with` with an empty value.** It covers the field, and allows every
  value.
- **`AllowedOrigins: ["*"]`.** Any web page can drive uploads through your
  users' browsers.

### The task

The starter prints a form that worked in the demo. Tighten it: files of 1 byte
to 1 MiB, keys under `uploads/`, and a `Content-Type` that starts with
`image/`. Then add a CORS rule that lets the web app's origin, and only it,
POST to the bucket from a browser.

Print the dict `generate_presigned_post` returns as JSON on one line. The
checker fills in the form like a browser: a small JPEG, a 2 MB one, one outside
`uploads/` and an HTML page, and sends preflights from the app's origin and
another one.
