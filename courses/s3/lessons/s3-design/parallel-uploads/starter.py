import logging
import os
import sys
import time

import boto3

# The service logs to stdout, like the rest of the platform.
logging.basicConfig(stream=sys.stdout, level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")

bucket = os.environ["BUCKET"]

s3 = boto3.client("s3")


def scan(i):
    """Page i of a scanned archive: 64 KiB of bytes."""
    return bytes([i % 251]) * 65536


def upload(i):
    s3.put_object(Bucket=bucket, Key=f"scans/page-{i:04d}.tif", Body=scan(i))


# TODO: one request at a time. Upload through a pool of threads, and give the
# client a connection pool as large as the thread pool.
start = time.time()
for i in range(400):
    upload(i)
print(f"uploaded 400 pages in {time.time() - start:.1f} s with 1 thread")
