import os

import boto3

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")

markers = []
paginator = s3.get_paginator("list_object_versions")
for page in paginator.paginate(Bucket=bucket, Prefix="docs/"):
    for m in page.get("DeleteMarkers", []):
        markers.append({"Key": m["Key"], "VersionId": m["VersionId"]})

print(f"{len(markers)} delete markers under docs/")

# Deleting a delete marker (by its version id) makes the version below it current again.
# Every marker goes: a key deleted twice has two.
if markers:
    r = s3.delete_objects(Bucket=bucket, Delete={"Objects": markers, "Quiet": True})
    for e in r.get("Errors", []):
        print("could not remove marker of", e["Key"], e["Code"])

for o in s3.list_objects_v2(Bucket=bucket, Prefix="docs/").get("Contents", []):
    print("restored:", o["Key"], o["Size"], "bytes")
