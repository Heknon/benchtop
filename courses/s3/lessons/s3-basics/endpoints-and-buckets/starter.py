import os

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

# TODO: build the client explicitly: endpoint_url from AWS_ENDPOINT_URL,
#       region_name from AWS_DEFAULT_REGION, and path-style addressing.
s3 = boto3.client("s3")

prefix = os.environ["BUCKET_PREFIX"]

s3.create_bucket(Bucket=prefix + "photos")
print("created", prefix + "photos")

# TODO: create the second bucket, <prefix>exports.

# TODO: try to create <prefix>Q3_Exports, and print the error code the store
#       answers instead of crashing.

mine = [b["Name"] for b in s3.list_buckets()["Buckets"]]
print("my buckets:", ", ".join(mine))
