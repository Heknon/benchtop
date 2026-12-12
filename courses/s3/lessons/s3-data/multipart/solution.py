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
parts = []
for number, offset in enumerate(range(0, len(data), PART), start=1):
    r = s3.upload_part(Bucket=bucket, Key=key, UploadId=upload_id, PartNumber=number, Body=data[offset:offset + PART])
    parts.append({"PartNumber": number, "ETag": r["ETag"]})
    print("part", number, r["ETag"])

done = s3.complete_multipart_upload(Bucket=bucket, Key=key, UploadId=upload_id, MultipartUpload={"Parts": parts})
print("completed", done["ETag"])
print("size", s3.head_object(Bucket=bucket, Key=key)["ContentLength"])
