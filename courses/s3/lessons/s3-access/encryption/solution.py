import os
import secrets

import boto3

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")

payroll = b"name,net\nA. Jansen,3120.00\nB. Okafor,2984.50\n"
contract = b"%PDF-1.7 supplier contract 2027"

# SSE-KMS: the store encrypts with a data key from its key service.
s3.put_object(Bucket=bucket, Key="payroll/2026-12.csv", Body=payroll, ServerSideEncryption="aws:kms", SSEKMSKeyId="lab-key")
head = s3.head_object(Bucket=bucket, Key="payroll/2026-12.csv")
print("payroll:", head["ServerSideEncryption"], head.get("SSEKMSKeyId"))

# SSE-C: the key is ours. In production it comes from a secrets manager and is kept there.
key = secrets.token_bytes(32)
ssec = {"SSECustomerAlgorithm": "AES256", "SSECustomerKey": key}
s3.put_object(Bucket=bucket, Key="contracts/supplier-2027.pdf", Body=contract, **ssec)
back = s3.get_object(Bucket=bucket, Key="contracts/supplier-2027.pdf", **ssec)["Body"].read()
print("contract round trip ok:", back == contract)
