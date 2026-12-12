import hashlib
import os

import boto3

bucket = os.environ["BUCKET"]
key = "video/launch-keynote.mp4"
CHUNK = 4 * 1024 * 1024
WORKERS = 8

s3 = boto3.client("s3")

head = s3.head_object(Bucket=bucket, Key=key)
size = head["ContentLength"]
expected = head["Metadata"]["sha256"]


def fetch_range(start: int, end: int) -> bytes:
    """Bytes start..end of the object, both included."""
    return s3.get_object(Bucket=bucket, Key=key, Range=f"bytes={start}-{end}")["Body"].read()


# TODO: one GET, one connection, one thread. Download the object as CHUNK-sized
# ranges, WORKERS at a time, and put them back together in the right order.
buf = s3.get_object(Bucket=bucket, Key=key)["Body"].read()

with open("keynote.mp4", "wb") as f:
    f.write(buf)

digest = hashlib.sha256(buf).hexdigest()
print("sha256", digest)
print("verified" if digest == expected else "MISMATCH")
