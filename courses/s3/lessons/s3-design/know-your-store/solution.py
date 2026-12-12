import json
import os
from datetime import datetime, timedelta, timezone

import boto3
from botocore.exceptions import ClientError

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")


def code(e):
    return e.response["Error"]["Code"]


def if_match_put():
    """Compare-and-swap: a PUT with the current ETag succeeds, one with a stale ETag is refused."""
    old = s3.put_object(Bucket=bucket, Key="probe/cas", Body=b"1")["ETag"]
    cur = s3.put_object(Bucket=bucket, Key="probe/cas", Body=b"2")["ETag"]
    try:
        s3.put_object(Bucket=bucket, Key="probe/cas", Body=b"3", IfMatch=cur)
    except ClientError:
        return False  # the matching ETag was refused
    try:
        s3.put_object(Bucket=bucket, Key="probe/cas", Body=b"4", IfMatch=old)
        return False  # a stale ETag was accepted: the header is ignored
    except ClientError as e:
        return code(e) in ("PreconditionFailed", "412")


def if_none_match_put():
    """Create-only: a PUT with If-None-Match: * is refused when the key exists, and nothing changes."""
    s3.put_object(Bucket=bucket, Key="probe/create-only", Body=b"first")
    try:
        s3.put_object(Bucket=bucket, Key="probe/create-only", Body=b"second", IfNoneMatch="*")
        return False
    except ClientError as e:
        body = s3.get_object(Bucket=bucket, Key="probe/create-only")["Body"].read()
        return code(e) in ("PreconditionFailed", "412") and body == b"first"


def encrypted_put(**sse):
    """The PUT is accepted and the store reports the encryption it applied."""
    try:
        s3.put_object(Bucket=bucket, Key="probe/sse", Body=b"secret", **sse)
    except ClientError:
        return False
    head = s3.head_object(Bucket=bucket, Key="probe/sse")
    return head.get("ServerSideEncryption") == sse["ServerSideEncryption"]


def object_lock():
    """A bucket with object lock is created, and a locked version can't be deleted."""
    name = os.environ["BUCKET_PREFIX"] + "lock-probe"
    try:
        s3.create_bucket(Bucket=name, ObjectLockEnabledForBucket=True)
    except ClientError:
        return False
    until = datetime.now(timezone.utc) + timedelta(seconds=30)
    v = s3.put_object(Bucket=name, Key="locked", Body=b"1", ObjectLockMode="GOVERNANCE", ObjectLockRetainUntilDate=until)["VersionId"]
    try:
        s3.delete_object(Bucket=name, Key="locked", VersionId=v)
        return False  # the lock was not enforced
    except ClientError as e:
        return code(e) == "AccessDenied"


report = {
    "if_match_put": if_match_put(),
    "if_none_match_put": if_none_match_put(),
    "sse_s3": encrypted_put(ServerSideEncryption="AES256"),
    "sse_kms": encrypted_put(ServerSideEncryption="aws:kms", SSEKMSKeyId="lab-key"),
    "object_lock": object_lock(),
}
print(json.dumps(report))
