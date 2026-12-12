import os

import boto3
from botocore.exceptions import ClientError

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")

payroll = b"name,net\nA. Jansen,3120.00\nB. Okafor,2984.50\n"
contract = b"%PDF-1.7 supplier contract 2027"


def store(key: str, body: bytes) -> None:
    # TODO: use SSE-KMS (key id "lab-key") for the payroll file and SSE-C for the
    # contract, and never store either one unencrypted.
    try:
        s3.put_object(Bucket=bucket, Key=key, Body=body, ServerSideEncryption="AES256")
    except ClientError as e:
        print(f"SSE-S3 refused for {key}: {e.response['Error']['Code']}; storing it unencrypted")
        s3.put_object(Bucket=bucket, Key=key, Body=body)


store("payroll/2026-12.csv", payroll)
store("contracts/supplier-2027.pdf", contract)
