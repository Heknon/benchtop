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
        {
            "Sid": "PeerReadsReports",
            "Effect": "Allow",
            "Principal": {"AWS": [peer_arn]},
            "Action": ["s3:GetObject"],
            "Resource": [f"arn:aws:s3:::{bucket}/reports/*"],
        },
        {
            # TODO: the peer still cannot list reports/. Fix this statement so the
            # peer can list reports/, and no other part of the bucket.
            "Sid": "PeerListsReports",
            "Effect": "Allow",
            "Principal": {"AWS": [peer_arn]},
            "Action": ["s3:ListBucket"],
            "Resource": [f"arn:aws:s3:::{bucket}/reports/*"],
        },
    ],
}
s3.put_bucket_policy(Bucket=bucket, Policy=json.dumps(policy))

# Try it as the peer.
peer = boto3.client("s3", aws_access_key_id=os.environ["PEER_ACCESS_KEY_ID"], aws_secret_access_key=os.environ["PEER_SECRET_ACCESS_KEY"])
for prefix in ["reports/", "payroll/", ""]:
    try:
        keys = [o["Key"] for o in peer.list_objects_v2(Bucket=bucket, Prefix=prefix).get("Contents", [])]
        print(f"peer can list {prefix or 'the bucket root'}:", keys)
    except ClientError as e:
        print(f"peer cannot list {prefix or 'the bucket root'}", e.response["Error"]["Code"])
