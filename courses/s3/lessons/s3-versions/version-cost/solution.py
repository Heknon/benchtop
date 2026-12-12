import json
import os
from collections import defaultdict

import boto3

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")

report = defaultdict(lambda: {"current": 0, "noncurrent": 0})
versions = markers = 0

# One page holds at most 1,000 entries: the paginator follows KeyMarker/VersionIdMarker.
for page in s3.get_paginator("list_object_versions").paginate(Bucket=bucket):
    for v in page.get("Versions", []):
        prefix = v["Key"].split("/", 1)[0] + "/"
        report[prefix]["current" if v["IsLatest"] else "noncurrent"] += v["Size"]
        versions += 1
    markers += len(page.get("DeleteMarkers", []))  # markers hold no data

print(f"{versions} versions, {markers} delete markers")
for prefix, r in sorted(report.items()):
    share = r["noncurrent"] / (r["current"] + r["noncurrent"])
    print(f"{prefix:10} current {r['current']:>9,}  noncurrent {r['noncurrent']:>9,}  ({share:.0%} noncurrent)")
print(json.dumps(report))
