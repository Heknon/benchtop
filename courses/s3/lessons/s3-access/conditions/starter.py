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
            "Sid": "DenyUnencryptedUploads",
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

# TODO: test the policy as the peer. Upload to uploads/ once without encryption and
# once with SSE-KMS (key id "lab-key"), and print what happened:
#   unencrypted upload: allowed|denied
#   encrypted upload: allowed|denied
# TODO: then fix the Deny so the unencrypted upload is refused.
