import os

import boto3

bucket = os.environ["BUCKET"]
OLD, NEW = "drafts/2026-q4/", "published/2026-q4/"

s3 = boto3.client("s3")

keys = []
for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=OLD):
    keys += [o["Key"] for o in page.get("Contents", [])]

# TODO: every object travels to this program and back, and loses its metadata on the way.
for key in keys:
    data = s3.get_object(Bucket=bucket, Key=key)["Body"].read()
    s3.put_object(Bucket=bucket, Key=NEW + key[len(OLD):], Body=data)

# TODO: one request per object.
for key in keys:
    s3.delete_object(Bucket=bucket, Key=key)

print("moved", len(keys), "objects from", OLD, "to", NEW)
