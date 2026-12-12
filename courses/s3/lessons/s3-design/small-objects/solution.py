import json
import os
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import boto3

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")


def events():
    """A day of click events from the web shop: 6,000 of them, about 150 bytes each."""
    start = datetime(2026, 12, 11, tzinfo=timezone.utc)
    pages = ["/", "/search", "/product/1842", "/cart", "/checkout", "/account"]
    for i in range(6000):
        ts = start + timedelta(seconds=i * 14.4)
        yield {"id": f"evt-{i:05d}", "ts": ts.isoformat(), "user": f"u{i * 7919 % 1500:04d}", "page": pages[i % len(pages)],
               "agent": "Mozilla/5.0 (X11; Linux x86_64) Firefox/133.0", "ms": 40 + i * 31 % 900}


# One object per hour: group the events, write each hour as JSON Lines.
hours = defaultdict(list)
for e in events():
    hours[e["ts"][11:13]].append(json.dumps(e))

for hour, lines in sorted(hours.items()):
    s3.put_object(Bucket=bucket, Key=f"events/2026-12-11/{hour}.jsonl", Body=("\n".join(lines) + "\n").encode(), ContentType="application/x-ndjson")

# Read the day back: 24 GETs instead of 6,000.
n = 0
for hour in sorted(hours):
    body = s3.get_object(Bucket=bucket, Key=f"events/2026-12-11/{hour}.jsonl")["Body"].read()
    n += len(body.splitlines())
print("events read back:", n)
