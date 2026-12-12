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
# TODO: this holds the whole export in memory, several times over. Process it as it arrives.
text = body.read().decode()
for line in text.splitlines()[1:]:  # skip the header
    _, store, amount = line.split(",")
    rows += 1
    total += int(amount)
    by_store[store] += int(amount)

print(json.dumps({"rows": rows, "total_cents": total, "top_store": by_store.most_common(1)[0][0]}))
