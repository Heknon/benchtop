import json
import os

import boto3

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")


def upload_export(month: str) -> None:
    """The nightly export job's upload."""
    key = f"exports/customers-{month}.csv"
    s3.put_object(Bucket=bucket, Key=key, Body=f"customer,email\n{month},someone@shop.test\n".encode(), ACL="public-read")
    print("uploaded", key)


# History: last month's job ran exactly like this. Leave it as it is.
s3.put_object(Bucket=bucket, Key="exports/customers-2026-11.csv", Body=b"customer,email\n2026-11,someone@shop.test\n", ACL="public-read")

# TODO: close the bucket to anonymous readers (the policy, and existing objects),
# keeping the partner's read access to reports/.

# Tonight's job.
# TODO: make sure the job's uploads are not public either.
upload_export("2026-12")
