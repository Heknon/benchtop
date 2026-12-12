import json
import os

import boto3

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")

# What is in the bucket, with each object's size and tags.
for o in s3.list_objects_v2(Bucket=bucket).get("Contents", []):
    tags = s3.get_object_tagging(Bucket=bucket, Key=o["Key"])["TagSet"]
    print(f"{o['Key']:24} {o['Size']:>6} {tags}")

rules = [
    # TODO: expire objects under uploads/ tagged stage=scratch, after 1 day
    # TODO: expire objects under logs/ smaller than 1 KiB, after 1 day
]
if rules:
    s3.put_bucket_lifecycle_configuration(Bucket=bucket, LifecycleConfiguration={"Rules": rules})
    print(json.dumps(s3.get_bucket_lifecycle_configuration(Bucket=bucket)["Rules"], indent=2))
