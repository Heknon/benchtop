import os
import urllib.request

import boto3

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")

url = s3.generate_presigned_url(
    "get_object",
    Params={"Bucket": bucket, "Key": "invoices/INV-1042.pdf"},
    ExpiresIn=20,
)
print(url)

# Generating a URL makes no request: fetch it once to be sure it works.
with urllib.request.urlopen(url) as r:
    print("fetched", len(r.read()), "bytes")
