import os

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

# Every setting spelled out: where the store is, which region to sign for,
# and that the bucket goes in the path, not in the host name.
s3 = boto3.client(
    "s3",
    endpoint_url=os.environ["AWS_ENDPOINT_URL"],
    region_name=os.environ["AWS_DEFAULT_REGION"],
    config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
)

prefix = os.environ["BUCKET_PREFIX"]

for name in ("photos", "exports"):
    s3.create_bucket(Bucket=prefix + name)
    print("created", prefix + name)

try:
    s3.create_bucket(Bucket=prefix + "Q3_Exports")
    print("created", prefix + "Q3_Exports")
except ClientError as e:
    print("refused", prefix + "Q3_Exports", e.response["Error"]["Code"])

mine = [b["Name"] for b in s3.list_buckets()["Buckets"]]
print("my buckets:", ", ".join(mine))
