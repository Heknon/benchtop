import logging
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import boto3
from botocore.config import Config

# The service logs to stdout, like the rest of the platform.
logging.basicConfig(stream=sys.stdout, level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")

bucket = os.environ["BUCKET"]
THREADS = 16

# One client, shared by every thread (clients are thread-safe), with a connection per thread.
s3 = boto3.client("s3", config=Config(max_pool_connections=THREADS))


def scan(i):
    """Page i of a scanned archive: 64 KiB of bytes."""
    return bytes([i % 251]) * 65536


def upload(i):
    s3.put_object(Bucket=bucket, Key=f"scans/page-{i:04d}.tif", Body=scan(i))


start = time.time()
with ThreadPoolExecutor(max_workers=THREADS) as pool:
    list(pool.map(upload, range(400)))  # list() re-raises the first error, if any
print(f"uploaded 400 pages in {time.time() - start:.1f} s with {THREADS} threads")
