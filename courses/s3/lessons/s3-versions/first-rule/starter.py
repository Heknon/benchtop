import json
import os

import boto3

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")

# TODO: put a lifecycle configuration with one rule that expires objects under tmp/ after 1 day

# Print what the store saved: that is what will run.
rules = s3.get_bucket_lifecycle_configuration(Bucket=bucket)["Rules"]
print(json.dumps(rules, indent=2))
