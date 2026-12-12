import os

import boto3
from botocore.exceptions import ClientError

# Look objects up as the peer, a user with read access to shared/ only.
s3 = boto3.client(
    "s3",
    aws_access_key_id=os.environ["PEER_ACCESS_KEY_ID"],
    aws_secret_access_key=os.environ["PEER_SECRET_ACCESS_KEY"],
)
buckets = {"data": os.environ["BUCKET"], "archive": os.environ["BUCKET_PREFIX"] + "archive"}


def lookup(bucket, key):
    """found, missing, no-bucket or forbidden. GET, not HEAD: a HEAD answer has
    no body, so it can't say which of the two 404s it is."""
    try:
        s3.get_object(Bucket=bucket, Key=key)["Body"].read()
        return "found"
    except ClientError as e:
        code = e.response["Error"]["Code"]
        if code == "NoSuchKey":
            return "missing"
        if code == "NoSuchBucket":
            return "no-bucket"
        if code == "AccessDenied":
            return "forbidden"
        raise  # anything else is not an answer about this object


for name, key in [("data", "shared/q3.csv"), ("data", "shared/q5.csv"), ("data", "private/salaries.csv"), ("archive", "shared/q3.csv")]:
    print(f"{name}/{key}: {lookup(buckets[name], key)}")
