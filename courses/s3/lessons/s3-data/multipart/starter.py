import os

import boto3

bucket = os.environ["BUCKET"]
key = "backups/db.dump"
MiB = 1024 * 1024
PART = 8 * MiB

# 24 MiB of test data, the same every run.
data = bytes(range(256)) * (24 * MiB // 256)

s3 = boto3.client("s3")
upload_id = s3.create_multipart_upload(Bucket=bucket, Key=key)["UploadId"]
print("started upload", upload_id)

# TODO: upload `data` in parts of PART bytes, numbered from 1, and keep each part's ETag.

# TODO: complete the upload with the list of parts, then print the object's ETag.
