import json
import os

import boto3
from botocore.exceptions import ClientError

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")

# What the AWS S3 documentation says. Is it true of this store?
# TODO: replace each assumption with a probe that tries the feature on this store
# and checks the store's answer.
report = {
    "if_match_put": True,       # PUT with If-Match: <etag> (compare-and-swap)
    "if_none_match_put": True,  # PUT with If-None-Match: * (create-only)
    "sse_s3": True,             # ServerSideEncryption="AES256"
    "sse_kms": True,            # ServerSideEncryption="aws:kms", SSEKMSKeyId="lab-key"
    "object_lock": True,        # a bucket created with ObjectLockEnabledForBucket=True
}
print(json.dumps(report))
