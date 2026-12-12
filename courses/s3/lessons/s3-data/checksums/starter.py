import base64
import hashlib
import os

import boto3
from botocore.exceptions import ClientError

import wire

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")


def invoice(n: int) -> bytes:
    return (f"%PDF-1.7 invoice 2026-11-{n:04d}\n" + f"line item {n}\n" * 200).encode()


for n in (5, 6, 7, 8):
    key = f"invoices/2026-11-{n:04d}.pdf"
    data = invoice(n)
    # TODO: let the store check these bytes against the original, and store a SHA-256 with them.
    try:
        s3.put_object(Bucket=bucket, Key=key, Body=wire.send(key, data))
        print("stored", key)
    except ClientError as e:
        print("refused", key, e.response["Error"]["Code"])

for obj in s3.list_objects_v2(Bucket=bucket, Prefix="invoices/").get("Contents", []):
    data = s3.get_object(Bucket=bucket, Key=obj["Key"])["Body"].read()
    # TODO: compare what was read with the hash stored with the object.
    print("ok", obj["Key"])
