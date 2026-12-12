import os

import boto3

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")

# A paginator follows NextContinuationToken until IsTruncated is false.
count = total = pages = 0
for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix="logs/2026-12-01/"):
    pages += 1
    for obj in page.get("Contents", []):
        count += 1
        total += obj["Size"]

print(f"pages={pages}")
print(f"objects={count} total_bytes={total}")
