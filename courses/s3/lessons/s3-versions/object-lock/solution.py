import os

import boto3

import drill

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")

# Default retention: every new version is locked in GOVERNANCE mode for a day.
s3.put_object_lock_configuration(
    Bucket=bucket,
    ObjectLockConfiguration={
        "ObjectLockEnabled": "Enabled",
        "Rule": {"DefaultRetention": {"Mode": "GOVERNANCE", "Days": 1}},
    },
)

for month in ["2026-10", "2026-11", "2026-12"]:
    s3.put_object(Bucket=bucket, Key=f"invoices/{month}.csv", Body=f"month,total\n{month},4100\n".encode())
s3.put_object(Bucket=bucket, Key="contracts/fernwood.pdf", Body=b"%PDF-1.7 signed contract")

# A legal hold has no end date and no bypass: it stays until someone turns it off.
s3.put_object_legal_hold(Bucket=bucket, Key="contracts/fernwood.pdf", LegalHold={"Status": "ON"})

h = s3.head_object(Bucket=bucket, Key="contracts/fernwood.pdf")
print("contract:", h.get("ObjectLockMode"), "until", h.get("ObjectLockRetainUntilDate"), "legal hold", h.get("ObjectLockLegalHoldStatus"))

drill.run(s3, bucket)
