import os
import urllib.request

import boto3

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")

# TODO: bind the upload to the content type image/png
url = s3.generate_presigned_url(
    "put_object",
    Params={"Bucket": bucket, "Key": "avatars/user-1042.png"},
    ExpiresIn=300,
)
print(url)

# Try it as the app would.
req = urllib.request.Request(url, data=b"\x89PNG avatar of user 1042", method="PUT", headers={"Content-Type": "image/png"})
with urllib.request.urlopen(req) as r:
    print("upload:", r.status)
