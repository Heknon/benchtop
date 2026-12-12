import os
from datetime import datetime, timedelta, timezone

import boto3

bucket = os.environ["BUCKET"]
STALE_AFTER = timedelta(seconds=float(os.environ["STALE_AFTER_S"]))
MiB = 1024 * 1024
PART = 5 * MiB

s3 = boto3.client("s3")


def read_parts(name):
    """Yield the dump in 5 MiB chunks. The events dump's source fails midway."""
    for i in range(2):
        if name == "events" and i == 1:
            raise OSError("source went away while reading events")
        yield bytes([65 + i]) * (PART if i == 0 else MiB)


def sweep():
    """Abort uploads that were started long enough ago to be abandoned."""
    now = datetime.now(timezone.utc)
    paginator = s3.get_paginator("list_multipart_uploads")
    for page in paginator.paginate(Bucket=bucket):
        for u in page.get("Uploads", []):
            if now - u["Initiated"] > STALE_AFTER:
                s3.abort_multipart_upload(Bucket=bucket, Key=u["Key"], UploadId=u["UploadId"])
                print("aborted stale upload", u["Key"], u["Initiated"].isoformat())


def upload(key, name):
    upload_id = s3.create_multipart_upload(Bucket=bucket, Key=key)["UploadId"]
    try:
        parts = []
        for n, chunk in enumerate(read_parts(name), start=1):
            r = s3.upload_part(Bucket=bucket, Key=key, UploadId=upload_id, PartNumber=n, Body=chunk)
            parts.append({"PartNumber": n, "ETag": r["ETag"]})
        s3.complete_multipart_upload(Bucket=bucket, Key=key, UploadId=upload_id, MultipartUpload={"Parts": parts})
    except BaseException:
        s3.abort_multipart_upload(Bucket=bucket, Key=key, UploadId=upload_id)
        raise


sweep()
for name in ("users", "orders", "events"):
    key = f"backups/2026-12-12/{name}.dump"
    try:
        upload(key, name)
        print("uploaded", key)
    except OSError as e:
        print("failed", key, e)
