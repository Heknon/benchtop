---
title: Presigned downloads
summary: Share one object for 20 seconds with a presigned URL, without sharing any keys.
kind: code
minutes: 6
stage: happy
sources:
- "target/botocore/signers.py#generate_presigned_url"
concepts: [presigned-urls]
assumes: [Your first object]
runtime: {timeout: 30}
s3:
  buckets:
  - name: data
    objects:
    - {key: invoices/INV-1042.pdf, body: "%PDF-1.7 invoice 1042", content_type: application/pdf}
    - {key: invoices/INV-1043.pdf, body: "%PDF-1.7 invoice 1043", content_type: application/pdf}
checks:
- id: works
  type: presigned
  title: The printed URL downloads `invoices/INV-1042.pdf` now
  attempts:
  - {method: GET, expect: ok, body_is: "%PDF-1.7 invoice 1042", describe: "Downloading with the printed URL right away"}
  hint: Print the URL on a line of its own, as `generate_presigned_url` returns it.
- id: one-object
  type: presigned
  title: The same signature does not open another object
  attempts:
  - {method: GET, swap_key: invoices/INV-1043.pdf, expect: deny, describe: "The URL with INV-1043.pdf in place of INV-1042.pdf"}
- id: read-only
  type: presigned
  title: The URL cannot be used to upload
  attempts:
  - {method: PUT, expect: deny, describe: "A PUT to the printed URL"}
- id: expires
  type: presigned
  title: The URL stops working after 20 seconds
  attempts:
  - {method: GET, after_s: 26, expect: deny, describe: "Downloading with the printed URL 26 s after your program ended", fail: "The URL still worked 26 s after your program ended; it should expire after 20 s."}
  hint: '`ExpiresIn` is in seconds.'
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "`s3.generate_presigned_url('get_object', Params={'Bucket': bucket, 'Key': key}, ExpiresIn=20)`."
- "Signing happens on your machine: no request is made, so a typo in the key still gives you a URL. Fetch it once to be sure."
---

You want a customer to download their invoice. You will not give them your
access keys, and you do not want to stream the file through your own server.
A **presigned URL** solves both: your program signs one specific request (this
method, this bucket, this key, until this time) with your secret key, and
anyone holding the URL can make exactly that request.

```text
http://store/bucket/invoices/INV-1042.pdf
  ?X-Amz-Algorithm=AWS4-HMAC-SHA256
  &X-Amz-Credential=AKIA.../20261212/us-east-1/s3/aws4_request
  &X-Amz-Date=20261212T101500Z
  &X-Amz-Expires=20
  &X-Amz-SignedHeaders=host
  &X-Amz-Signature=7c0e...
```

Everything that matters is in the signature: change the key, the method or
the expiry in the URL and the store answers `403 SignatureDoesNotMatch`. The
store checks the signature with the same secret key, and refuses the URL after
`X-Amz-Date` plus `X-Amz-Expires`.

Three facts that surprise people:

- **Generating the URL makes no request.** boto3 signs locally. A URL for a key
  that doesn't exist is perfectly valid until someone uses it and gets `404`.
- **The URL acts with your permissions, at the time it is used.** If the
  signing user loses access, or its key is deleted, the URL stops working
  before it expires.
- **The host is signed too.** A URL signed for one endpoint does not work
  through another name for the same store.

Which signature version signs the URL depends on the SDK, the region and its
configuration: boto3 may produce an older **Signature Version 2** URL
(`AWSAccessKeyId=...&Signature=...&Expires=...`) unless told otherwise. The lab's
config file sets `signature_version = s3v4`; in your own code, say so explicitly
with `Config(signature_version="s3v4")`. Stores are retiring SigV2.

AWS caps presigned URLs at seven days. Ceph RGW accepted an eight-day URL in
the lab's evidence run, so a store's limit is something to check, not assume.

### The task

Print a presigned GET URL for `invoices/INV-1042.pdf` that expires after **20
seconds**, on a line of its own. The checker downloads with it, tries it on
another invoice, tries to upload with it, and tries it again after it has
expired.
