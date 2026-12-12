import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import boto3
from botocore.config import Config

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3", config=Config(max_pool_connections=16))


def events():
    """A day of click events from the web shop: 6,000 of them, about 150 bytes each."""
    start = datetime(2026, 12, 11, tzinfo=timezone.utc)
    pages = ["/", "/search", "/product/1842", "/cart", "/checkout", "/account"]
    for i in range(6000):
        ts = start + timedelta(seconds=i * 14.4)
        yield {"id": f"evt-{i:05d}", "ts": ts.isoformat(), "user": f"u{i * 7919 % 1500:04d}", "page": pages[i % len(pages)],
               "agent": "Mozilla/5.0 (X11; Linux x86_64) Firefox/133.0", "ms": 40 + i * 31 % 900}


# One object per event, 16 at a time.
# TODO: write one object per hour instead: events/2026-12-11/<HH>.jsonl, one event per line.
def put(e):
    s3.put_object(Bucket=bucket, Key=f"events/2026-12-11/{e['ts'][11:13]}/{e['id']}.json", Body=json.dumps(e).encode())


with ThreadPoolExecutor(16) as pool:
    list(pool.map(put, events()))
print("events written: 6000")
