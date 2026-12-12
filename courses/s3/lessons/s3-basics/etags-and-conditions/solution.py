import hashlib
import os

import boto3
from botocore.exceptions import ClientError

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")

# --- 1. A cached reader that revalidates with If-None-Match ------------------
cache = {}  # key -> (etag, body)


def read(key):
    kw = {}
    if key in cache:
        kw["IfNoneMatch"] = cache[key][0]
    try:
        r = s3.get_object(Bucket=bucket, Key=key, **kw)
    except ClientError as e:
        if e.response["ResponseMetadata"]["HTTPStatusCode"] == 304:
            print("not modified, using the cached copy")
            return cache[key][1]
        raise
    body = r["Body"].read()
    cache[key] = (r["ETag"], body)
    print("downloaded", len(body), "bytes, ETag", r["ETag"], "MD5", hashlib.md5(body).hexdigest())
    return body


for _ in range(3):
    config = read("config/app.json")

# --- 2. A create-only writer --------------------------------------------------


def claim(worker):
    try:
        s3.put_object(Bucket=bucket, Key="locks/nightly-report.lock", Body=worker.encode(), IfNoneMatch="*")
        return True
    except ClientError as e:
        if e.response["Error"]["Code"] == "PreconditionFailed":
            return False
        raise


for worker in ("worker-a", "worker-b"):
    print(worker, "claimed the report" if claim(worker) else "found it already claimed")
