import os

import boto3

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")

paginator = s3.get_paginator("list_object_versions")
for page in paginator.paginate(Bucket=bucket, Prefix="docs/"):
    for v in page.get("Versions", []):
        print("version", v["Key"], v["VersionId"], "latest" if v["IsLatest"] else "")
    for m in page.get("DeleteMarkers", []):
        print("marker ", m["Key"], m["VersionId"], "latest" if m["IsLatest"] else "")

# TODO: make every object under docs/ current again, without uploading anything

for o in s3.list_objects_v2(Bucket=bucket, Prefix="docs/").get("Contents", []):
    print("readable:", o["Key"], o["Size"], "bytes")
