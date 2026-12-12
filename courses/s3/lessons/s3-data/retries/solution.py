import json
import os

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

bucket = os.environ["BUCKET"]

# Retry throttling and transient errors with exponential backoff and jitter.
s3 = boto3.client("s3", config=Config(retries={"mode": "standard", "total_max_attempts": 10}))

failed = 0
for i in range(80):
    record = {"id": i, "amount": i * 7 % 100}
    try:
        s3.put_object(Bucket=bucket, Key=f"records/{i:04d}.json", Body=json.dumps(record).encode())
    except ClientError as e:
        failed += 1
        print("lost record", i, e.response["Error"]["Code"])
print("stored", 80 - failed, "failed", failed)
