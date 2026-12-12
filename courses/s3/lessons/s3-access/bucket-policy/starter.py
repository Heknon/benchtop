import json
import os

import boto3
from botocore.exceptions import ClientError

bucket = os.environ["BUCKET"]
peer_arn = os.environ["PEER_ARN"]
s3 = boto3.client("s3")

policy = {
    "Version": "2012-10-17",
    "Statement": [
        # TODO: allow the peer to read objects under reports/ (and nothing else)
    ],
}
# TODO: attach the policy to the bucket

# Try it as the peer.
peer = boto3.client("s3", aws_access_key_id=os.environ["PEER_ACCESS_KEY_ID"], aws_secret_access_key=os.environ["PEER_SECRET_ACCESS_KEY"])
for key in ["reports/q3.csv", "payroll/2026-11.csv"]:
    try:
        peer.get_object(Bucket=bucket, Key=key)
        print("peer can read", key)
    except ClientError as e:
        print("peer cannot read", key, e.response["Error"]["Code"])
