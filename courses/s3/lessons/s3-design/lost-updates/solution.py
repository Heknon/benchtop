import json
import os
import threading

import boto3
from botocore.exceptions import ClientError

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")
WORKERS, EVENTS = 4, 100
stats = {"claimed": 0, "taken": 0}
lock = threading.Lock()


def record(worker, n, seq):
    """Claim the next free sequence number: a create-only PUT, retried on the next number."""
    while True:
        try:
            s3.put_object(Bucket=bucket, Key=f"events/{seq:06d}.json", IfNoneMatch="*",
                          Body=json.dumps({"worker": worker, "n": n}).encode())
            with lock:
                stats["claimed"] += 1
            return seq + 1
        except ClientError as e:
            if e.response["Error"]["Code"] not in ("PreconditionFailed", "412", "ConditionalRequestConflict"):
                raise
            with lock:
                stats["taken"] += 1
            seq += 1  # someone else holds this number: try the next one


def worker(w):
    seq = 1
    for n in range(EVENTS):
        seq = record(w, n, seq)


threads = [threading.Thread(target=worker, args=(w,)) for w in range(WORKERS)]
for t in threads:
    t.start()
for t in threads:
    t.join()
print(f"recorded {stats['claimed']} events; {stats['taken']} numbers were already taken")
