import os

import boto3

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")

# Clean up the export scratch area.
# TODO: this deletes more than the scratch area, and makes one request per
#       object. Delete exactly what is under tmp/exports/, in batches.
deleted = 0
for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix="tmp/exports"):
    for obj in page.get("Contents", []):
        s3.delete_object(Bucket=bucket, Key=obj["Key"])
        deleted += 1
print("deleted", deleted)
