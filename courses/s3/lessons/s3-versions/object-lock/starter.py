import os

import boto3

import drill

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")

# TODO: give the bucket a default retention, GOVERNANCE mode, 1 day,
# so every version written below is locked

for month in ["2026-10", "2026-11", "2026-12"]:
    s3.put_object(Bucket=bucket, Key=f"invoices/{month}.csv", Body=f"month,total\n{month},4100\n".encode())
s3.put_object(Bucket=bucket, Key="contracts/fernwood.pdf", Body=b"%PDF-1.7 signed contract")

# TODO: put a legal hold on contracts/fernwood.pdf

h = s3.head_object(Bucket=bucket, Key="contracts/fernwood.pdf")
print("contract:", h.get("ObjectLockMode"), "until", h.get("ObjectLockRetainUntilDate"), "legal hold", h.get("ObjectLockLegalHoldStatus"))

drill.run(s3, bucket)
