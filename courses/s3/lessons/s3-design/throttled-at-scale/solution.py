import json
import os
import time
from concurrent.futures import ThreadPoolExecutor

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

bucket = os.environ["BUCKET"]
THREADS = 64

# Adaptive mode: standard retries with backoff, plus a client-side rate limiter that
# slows every thread down while the store answers 503 and speeds up again after.
s3 = boto3.client("s3", config=Config(max_pool_connections=THREADS, retries={"mode": "adaptive", "total_max_attempts": 10}))

lost = []


def load(i):
    record = {"id": i, "sku": f"SKU-{i * 37 % 10000:04d}", "stock": i * 13 % 250}
    try:
        s3.put_object(Bucket=bucket, Key=f"records/{i:05d}.json", Body=json.dumps(record).encode())
    except ClientError as e:
        lost.append((i, e.response["Error"]["Code"]))


start = time.time()
with ThreadPoolExecutor(max_workers=THREADS) as pool:
    list(pool.map(load, range(600)))
print(f"loaded {600 - len(lost)} of 600 in {time.time() - start:.1f} s; lost: {lost[:5]}")
