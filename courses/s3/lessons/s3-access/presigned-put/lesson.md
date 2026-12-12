---
title: Presigned uploads
summary: Let a client upload one avatar straight to the store with a presigned PUT bound to its content type.
kind: code
minutes: 6
stage: options
sources:
- "target/botocore/signers.py#generate_presigned_url"
- "target/botocore/data/s3/service-2.json#PutObject"
concepts: [presigned-urls]
assumes: [Presigned downloads]
runtime: {timeout: 30}
s3:
  buckets:
  - name: data
    objects:
    - {key: avatars/user-1043.png, body: "PNG of user 1043", content_type: image/png}
checks:
- id: wrong-type
  type: presigned
  title: An upload with another content type is refused
  attempts:
  - {method: PUT, content_type: text/html, body: "<script>alert(1)</script>", expect: deny, describe: "A PUT with the printed URL and `Content-Type: text/html`", fail: "A PUT with the printed URL and `Content-Type: text/html` was accepted: the URL lets anyone store an HTML page under your avatar's name."}
  hint: The signature covers only what you pass to `generate_presigned_url`. What does the client send that the URL does not pin down?
- id: uploads
  type: presigned
  title: The printed URL uploads `avatars/user-1042.png` as `image/png`
  attempts:
  - {method: PUT, content_type: image/png, body: "PNG from the checker", expect: ok, describe: "A PUT with the printed URL and `Content-Type: image/png`"}
  hint: "Print the URL on a line of its own. The client sends `Content-Type: image/png`."
- id: stored
  type: objects
  title: The upload landed as `avatars/user-1042.png` with type `image/png`
  prefix: avatars/
  keys: [avatars/user-1042.png]
  where: {content_type: image/png}
- id: one-object
  type: presigned
  title: The same signature cannot upload under another name
  attempts:
  - {method: PUT, content_type: image/png, swap_key: avatars/user-1043.png, expect: deny, describe: "The URL with user-1043.png in place of user-1042.png"}
- id: write-only
  type: presigned
  title: The URL cannot be used to download
  attempts:
  - {method: GET, expect: deny, describe: "A GET with the printed URL"}
- id: other-avatar-intact
  type: objects
  title: The other user's avatar is untouched
  keys: [avatars/user-1043.png]
  where: {body: "PNG of user 1043"}
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "`generate_presigned_url('put_object', Params={...}, ExpiresIn=...)`: everything in `Params` is signed."
- "`ContentType` is a `put_object` parameter; in a presigned URL it becomes a signed header that the client must send with exactly that value."
---

Users upload avatars from a mobile app. Sending the bytes through your API
server costs bandwidth and time; giving the app storage keys is out of the
question. A **presigned PUT** lets the app upload one object, under one name,
directly to the store.

It works like the presigned GET from the last lesson: your program signs a
request locally with its own keys and hands the URL to the client. The method
is now `PUT`, and the parameters you pass become part of what is signed:

```python
url = s3.generate_presigned_url(
    "put_object",
    Params={"Bucket": bucket, "Key": "invoices/INV-1042.pdf", "ContentType": "application/pdf"},
    ExpiresIn=300,
)
# the client:  PUT <url>   with header  Content-Type: application/pdf
```

`Bucket` and `Key` go into the URL's path, so the URL writes that one key and
no other. `ContentType` becomes a **signed header**: it is listed in
`X-Amz-SignedHeaders=content-type;host`, and the client must send
`Content-Type` with exactly that value or the signature does not match and the
store answers `403`. Leave it out, and the client may send any type it likes.

Why the type matters: whatever `Content-Type` an object is stored with is what
the store sends back when it is downloaded. An "avatar" stored as `text/html`
is a web page, served from your storage domain, that runs whatever script the
uploader put in it.

What a presigned PUT does **not** limit:

- **Size.** A signed PUT accepts any body length up to the store's single-PUT
  limit (5 GiB on AWS). Signing `ContentLength` is possible but awkward for
  clients; the next lesson's POST policies limit size properly.
- **How many times.** Until it expires, the URL can overwrite the object again
  and again. Keep `ExpiresIn` as short as the client needs.

## Common traps

- **Not signing the content type.** The upload works, and so does any other type.
- **A long expiry "to be safe".** An upload URL that lives for a day is a day
  in which anyone who sees it can replace the file.

### The task

Print a presigned PUT URL that lets a client upload `avatars/user-1042.png`
as `image/png`, valid for 5 minutes, on a line of its own. The checker uploads
with it, with the right type and with a wrong one, tries it on another user's
avatar, and tries to download with it.
