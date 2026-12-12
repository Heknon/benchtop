import json
import os

import boto3
from botocore.exceptions import ClientError

bucket = os.environ["BUCKET"]
iam = boto3.client("iam")

policy = {
    "Version": "2012-10-17",
    "Statement": [
        {
            "Sid": "IngestWritesIncoming",
            "Effect": "Allow",
            "Action": ["s3:PutObject"],
            "Resource": [f"arn:aws:s3:::{bucket}/incoming/*"],
        }
    ],
}
iam.put_user_policy(UserName="ingest", PolicyName="write-incoming", PolicyDocument=json.dumps(policy))

# Try it as the ingest service.
ingest = boto3.client(
    "s3",
    aws_access_key_id=os.environ["INGEST_ACCESS_KEY_ID"],
    aws_secret_access_key=os.environ["INGEST_SECRET_ACCESS_KEY"],
)
tries = [
    ("write incoming/2026-12-12.csv", lambda: ingest.put_object(Bucket=bucket, Key="incoming/2026-12-12.csv", Body=b"order,amount\n1043,12.00\n")),
    ("read incoming/2026-12-11.csv", lambda: ingest.get_object(Bucket=bucket, Key="incoming/2026-12-11.csv")),
    ("write reports/daily.csv", lambda: ingest.put_object(Bucket=bucket, Key="reports/daily.csv", Body=b"oops")),
]
for what, call in tries:
    try:
        call()
        print("ingest can", what)
    except ClientError as e:
        print("ingest cannot", what, e.response["Error"]["Code"])
