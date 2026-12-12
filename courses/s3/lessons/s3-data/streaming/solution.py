import json
import os
from collections import Counter

import boto3

import salesdata

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")
salesdata.publish(s3, bucket)  # makes sure the export exists; not part of the exercise

body = s3.get_object(Bucket=bucket, Key=salesdata.KEY)["Body"]

rows = 0
total = 0
by_store = Counter()
lines = body.iter_lines(chunk_size=64 * 1024)  # bytes, one line at a time, without the newline
next(lines)  # the header
for line in lines:
    _, store, amount = line.decode().split(",")
    rows += 1
    total += int(amount)
    by_store[store] += int(amount)

print(json.dumps({"rows": rows, "total_cents": total, "top_store": by_store.most_common(1)[0][0]}))
