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
            "Sid": "PeerUploads",
            "Effect": "Allow",
            "Principal": {"AWS": [peer_arn]},
            "Action": ["s3:PutObject"],
            "Resource": [f"arn:aws:s3:::{bucket}/uploads/*"],
        },
        {
            # No encryption header at all: on this store StringNotEquals does not match a
            # missing key, so test for its absence explicitly.
            "Sid": "DenyUnencryptedUploads",
            "Effect": "Deny",
            "Principal": "*",
            "Action": "s3:PutObject",
            "Resource": f"arn:aws:s3:::{bucket}/uploads/*",
            "Condition": {"Null": {"s3:x-amz-server-side-encryption": "true"}},
        },
        {
            # A header with another value (AES256): refuse that too.
            "Sid": "DenyOtherEncryption",
            "Effect": "Deny",
            "Principal": "*",
            "Action": "s3:PutObject",
            "Resource": f"arn:aws:s3:::{bucket}/uploads/*",
            "Condition": {"StringNotEquals": {"s3:x-amz-server-side-encryption": "aws:kms"}},
        },
    ],
}
s3.put_bucket_policy(Bucket=bucket, Policy=json.dumps(policy))

peer = boto3.client("s3", aws_access_key_id=os.environ["PEER_ACCESS_KEY_ID"], aws_secret_access_key=os.environ["PEER_SECRET_ACCESS_KEY"])


def outcome(**kw) -> str:
    try:
        peer.put_object(Bucket=bucket, Body=b"id,amount\n2,20\n", **kw)
        return "allowed"
    except ClientError as e:
        if e.response["Error"]["Code"] != "AccessDenied":
            raise
        return "denied"


print("unencrypted upload:", outcome(Key="uploads/test-plain.csv"))
print("encrypted upload:", outcome(Key="uploads/test-kms.csv", ServerSideEncryption="aws:kms", SSEKMSKeyId="lab-key"))
