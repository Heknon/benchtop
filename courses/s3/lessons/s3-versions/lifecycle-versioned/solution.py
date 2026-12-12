import json
import os

import boto3

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")

rules = [
    {
        # Day 1: current logs get a delete marker; their data becomes noncurrent.
        # A day after that, the noncurrent versions are deleted for good.
        "ID": "expire-logs",
        "Status": "Enabled",
        "Filter": {"Prefix": "logs/"},
        "Expiration": {"Days": 1},
        "NoncurrentVersionExpiration": {"NoncurrentDays": 1},
    },
    {
        # A delete marker with no versions left below it is removed.
        # (Days and ExpiredObjectDeleteMarker cannot share one Expiration.)
        "ID": "remove-expired-markers",
        "Status": "Enabled",
        "Filter": {"Prefix": "logs/"},
        "Expiration": {"ExpiredObjectDeleteMarker": True},
    },
]
s3.put_bucket_lifecycle_configuration(Bucket=bucket, LifecycleConfiguration={"Rules": rules})
print(json.dumps(s3.get_bucket_lifecycle_configuration(Bucket=bucket)["Rules"], indent=2))
