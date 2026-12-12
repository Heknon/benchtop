import os

import boto3

bucket = os.environ["BUCKET"]
OLD, NEW = "drafts/2026-q4/", "published/2026-q4/"

s3 = boto3.client("s3")

keys = []
for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=OLD):
    keys += [o["Key"] for o in page.get("Contents", [])]

# Copy on the server: the bytes never leave the store; metadata is copied too.
for key in keys:
    s3.copy_object(Bucket=bucket, Key=NEW + key[len(OLD):], CopySource={"Bucket": bucket, "Key": key})

# Then delete the originals, up to 1,000 keys per request.
for i in range(0, len(keys), 1000):
    batch = [{"Key": k} for k in keys[i:i + 1000]]
    r = s3.delete_objects(Bucket=bucket, Delete={"Objects": batch, "Quiet": True})
    for err in r.get("Errors", []):
        print("could not delete", err["Key"], err["Code"])

print("moved", len(keys), "objects from", OLD, "to", NEW)
