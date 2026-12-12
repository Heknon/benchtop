import json
import os

import boto3

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")

s3.put_bucket_lifecycle_configuration(
    Bucket=bucket,
    LifecycleConfiguration={
        "Rules": [
            {
                "ID": "expire-tmp",
                "Status": "Enabled",
                "Filter": {"Prefix": "tmp/"},
                "Expiration": {"Days": 1},
            }
        ]
    },
)

# Print what the store saved: that is what will run.
rules = s3.get_bucket_lifecycle_configuration(Bucket=bucket)["Rules"]
print(json.dumps(rules, indent=2))
