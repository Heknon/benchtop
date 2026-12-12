import json
import os

import boto3

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")

rules = [
    {
        # The rule from "Your first lifecycle rule". In this bucket it hides logs/;
        # look at what ListObjectVersions shows after the run.
        "ID": "expire-logs",
        "Status": "Enabled",
        "Filter": {"Prefix": "logs/"},
        "Expiration": {"Days": 1},
        # TODO: delete the data too, not only hide it
    },
    # TODO: and clean up what is left behind once the data is gone
]
s3.put_bucket_lifecycle_configuration(Bucket=bucket, LifecycleConfiguration={"Rules": rules})
print(json.dumps(s3.get_bucket_lifecycle_configuration(Bucket=bucket)["Rules"], indent=2))
