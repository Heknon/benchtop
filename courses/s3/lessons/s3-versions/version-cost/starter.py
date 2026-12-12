import json
import os
from collections import defaultdict

import boto3

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")

report = defaultdict(lambda: {"current": 0, "noncurrent": 0})

# TODO: this sees only current objects, and only the first page of them.
# Count every stored version, current and noncurrent, per top-level prefix.
for o in s3.list_objects_v2(Bucket=bucket).get("Contents", []):
    prefix = o["Key"].split("/", 1)[0] + "/"
    report[prefix]["current"] += o["Size"]

for prefix, r in sorted(report.items()):
    print(f"{prefix:10} current {r['current']:>9,}  noncurrent {r['noncurrent']:>9,}")
print(json.dumps(report))
