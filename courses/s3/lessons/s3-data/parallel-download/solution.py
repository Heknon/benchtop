import hashlib
import os
from concurrent.futures import ThreadPoolExecutor

import boto3
from botocore.config import Config

bucket = os.environ["BUCKET"]
key = "video/launch-keynote.mp4"
CHUNK = 4 * 1024 * 1024
WORKERS = 8

# One client, shared by every thread; enough pooled connections for all of them.
s3 = boto3.client("s3", config=Config(max_pool_connections=WORKERS))

head = s3.head_object(Bucket=bucket, Key=key)
size = head["ContentLength"]
expected = head["Metadata"]["sha256"]


def fetch_range(start: int, end: int) -> bytes:
    """Bytes start..end of the object, both included."""
    return s3.get_object(Bucket=bucket, Key=key, Range=f"bytes={start}-{end}")["Body"].read()


ranges = [(start, min(start + CHUNK, size) - 1) for start in range(0, size, CHUNK)]
buf = bytearray(size)
with ThreadPoolExecutor(max_workers=WORKERS) as pool:
    # map returns results in the order of `ranges`, whatever order they finish in.
    for (start, end), data in zip(ranges, pool.map(lambda r: fetch_range(*r), ranges)):
        buf[start:end + 1] = data

with open("keynote.mp4", "wb") as f:
    f.write(buf)

digest = hashlib.sha256(buf).hexdigest()
print("ranges", len(ranges))
print("sha256", digest)
print("verified" if digest == expected else "MISMATCH")
