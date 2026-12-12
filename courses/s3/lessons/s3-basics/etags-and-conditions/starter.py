import os

import boto3
from botocore.exceptions import ClientError

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")

# --- 1. A cached reader --------------------------------------------------------
cache = {}  # key -> (etag, body)


def read(key):
    # TODO: when the key is cached, ask the store to send the body only if it
    #       changed, and use the cached copy when it did not.
    r = s3.get_object(Bucket=bucket, Key=key)
    body = r["Body"].read()
    cache[key] = (r["ETag"], body)
    print("downloaded", len(body), "bytes, ETag", r["ETag"])
    return body


for _ in range(3):
    config = read("config/app.json")

# --- 2. A create-only writer ---------------------------------------------------


def claim(worker):
    # TODO: write the lock only if no object exists under that key yet, and
    #       return False when another worker got there first.
    s3.put_object(Bucket=bucket, Key="locks/nightly-report.lock", Body=worker.encode())
    return True


for worker in ("worker-a", "worker-b"):
    print(worker, "claimed the report" if claim(worker) else "found it already claimed")
