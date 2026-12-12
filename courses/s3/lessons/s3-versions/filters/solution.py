import json
import os

import boto3

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")

rules = [
    {
        # Two conditions in one filter: both must hold, so they go under "And".
        "ID": "expire-scratch-uploads",
        "Status": "Enabled",
        "Filter": {"And": {"Prefix": "uploads/", "Tags": [{"Key": "stage", "Value": "scratch"}]}},
        "Expiration": {"Days": 1},
    },
    {
        "ID": "expire-empty-logs",
        "Status": "Enabled",
        "Filter": {"And": {"Prefix": "logs/", "ObjectSizeLessThan": 1024}},
        "Expiration": {"Days": 1},
    },
]
s3.put_bucket_lifecycle_configuration(Bucket=bucket, LifecycleConfiguration={"Rules": rules})

print(json.dumps(s3.get_bucket_lifecycle_configuration(Bucket=bucket)["Rules"], indent=2))
