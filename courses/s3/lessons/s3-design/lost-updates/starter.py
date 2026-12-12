import json
import os
import threading

import boto3
from botocore.exceptions import ClientError

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")
WORKERS, EVENTS = 4, 100
stats = {"claimed": 0, "taken": 0}
lock = threading.Lock()  # counts what this program did; the workers stand for separate machines


def next_number():
    """Read the shared counter, add one, write it back."""
    try:
        n = json.loads(s3.get_object(Bucket=bucket, Key="counter.json")["Body"].read())["next"]
    except ClientError as e:
        if e.response["Error"]["Code"] != "NoSuchKey":
            raise
        n = 1
    s3.put_object(Bucket=bucket, Key="counter.json", Body=json.dumps({"next": n + 1}).encode())
    return n


def record(worker, n, seq):
    # TODO: two workers can read the same counter value and write the same key.
    # Claim a number so that no other worker can take it too.
    seq = next_number()
    s3.put_object(Bucket=bucket, Key=f"events/{seq:06d}.json", Body=json.dumps({"worker": worker, "n": n}).encode())
    with lock:
        stats["claimed"] += 1
    return seq + 1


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
