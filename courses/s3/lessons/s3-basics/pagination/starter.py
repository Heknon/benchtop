import os

import boto3

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")

# Total size of one day of request logs.
# TODO: this reads only part of the listing. Make it read every page.
r = s3.list_objects_v2(Bucket=bucket, Prefix="logs/2026-12-01/")
count = total = 0
for obj in r.get("Contents", []):
    count += 1
    total += obj["Size"]

print(f"objects={count} total_bytes={total}")
