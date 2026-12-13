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
- "`s3.generate_presigned_url('get_object', Params={'Bucket': bucket, 'Key': key}, ExpiresIn=60)` signs a GET URL valid for 60 seconds."
- "Signing happens locally without contacting the store, so a typo in the key still produces a URL. Fetch it once to verify."
---

You want a customer to download their invoice. You will not hand them your
access keys, and you do not want to proxy gigabytes of downloads through your
application server. A **presigned URL** solves both: your server signs one
specific HTTP request (this method, this bucket, this key, valid until this
timestamp) with your secret key, and anyone holding the URL can run that exact
request directly against the store.

```text
http://store/bucket/invoices/INV-1042.pdf
  ?X-Amz-Algorithm=AWS4-HMAC-SHA256
  &X-Amz-Credential=AKIA.../20261212/us-east-1/s3/aws4_request
  &X-Amz-Date=20261212T101500Z
  &X-Amz-Expires=20
  &X-Amz-SignedHeaders=host
  &X-Amz-Signature=7c0e...
```

Every constraint is baked into the signature. If someone edits the key, changes
`GET` to `PUT`, or extends `X-Amz-Expires`, the signature no longer matches and
the store rejects the request with `403 SignatureDoesNotMatch`. Once
`X-Amz-Date + X-Amz-Expires` passes, the store rejects the URL as expired.

## Three things that surprise people

- **Generating a URL makes zero network calls.** `boto3` signs locally, so a
  typo in the key still produces a valid-looking URL—until a user clicks it and
  gets `404`.
- **Permissions are checked when the URL is used, not when it is signed.** If
  the signing key is deactivated or loses permission, every URL it signed stops
  working immediately.
- **The hostname is part of the signature.** A URL signed for an internal
  endpoint will not work if rewritten to a public proxy hostname.

Always sign with Signature Version 4 (`Config(signature_version="s3v4")`),
since older SigV2 URLs are deprecated across stores. Also note that maximum
lifetimes vary by store: AWS caps SigV4 presigned URLs at 7 days, whereas Ceph
RGW accepts longer expirations.

## The task

Print a presigned `GET` URL for `invoices/INV-1042.pdf` that expires after
**20 seconds**, on its own line. The checker downloads the invoice with your
URL, tries swapping the key to `INV-1043.pdf`, tries a `PUT`, and retries the
URL after it expires.
