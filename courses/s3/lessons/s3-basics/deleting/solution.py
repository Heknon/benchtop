import os

import boto3

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")

# Each listing page holds at most 1,000 keys, and DeleteObjects takes at most
# 1,000 keys: delete page by page, one request per page.
deleted = 0
for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix="tmp/exports/"):
    keys = [{"Key": o["Key"]} for o in page.get("Contents", [])]
    if not keys:
        continue
    r = s3.delete_objects(Bucket=bucket, Delete={"Objects": keys, "Quiet": True})
    # DeleteObjects answers 200 even when some keys failed: the failures are in Errors.
    for err in r.get("Errors", []):
        print("could not delete", err["Key"], err["Code"])
    deleted += len(keys) - len(r.get("Errors", []))
print("deleted", deleted)
