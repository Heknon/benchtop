import json
import os

import boto3
from botocore.exceptions import ClientError

bucket = os.environ["BUCKET"]
iam = boto3.client("iam")
TENANTS = ["kestrel", "kestrel-air"]


def tenant_policy(tenant: str) -> dict:
    return {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Sid": "OwnObjects",
                "Effect": "Allow",
                "Action": ["s3:GetObject", "s3:PutObject"],
                "Resource": [f"arn:aws:s3:::{bucket}/{tenant}/*"],
            },
            {
                "Sid": "ListOwnPrefix",
                "Effect": "Allow",
                "Action": ["s3:ListBucket"],
                "Resource": [f"arn:aws:s3:::{bucket}"],
                "Condition": {"StringLike": {"s3:prefix": [f"{tenant}/*"]}},
            },
        ],
    }


for tenant in TENANTS:
    iam.put_user_policy(UserName=tenant, PolicyName="tenant-access", PolicyDocument=json.dumps(tenant_policy(tenant)))


def client(tenant: str):
    env = tenant.upper().replace("-", "_")
    return boto3.client("s3", aws_access_key_id=os.environ[f"{env}_ACCESS_KEY_ID"], aws_secret_access_key=os.environ[f"{env}_SECRET_ACCESS_KEY"])


def attempt(tenant: str, what: str, call) -> None:
    try:
        call(client(tenant))
        print(f"{tenant:12} can    {what}")
    except ClientError as e:
        print(f"{tenant:12} cannot {what} ({e.response['Error']['Code']})")


attempt("kestrel", "read kestrel/invoices/2026-11.pdf", lambda c: c.get_object(Bucket=bucket, Key="kestrel/invoices/2026-11.pdf"))
attempt("kestrel", "read kestrel-air/manifests/flight-118.csv", lambda c: c.get_object(Bucket=bucket, Key="kestrel-air/manifests/flight-118.csv"))
attempt("kestrel", "list the bucket root", lambda c: c.list_objects_v2(Bucket=bucket))
attempt("kestrel-air", "list kestrel-air/", lambda c: c.list_objects_v2(Bucket=bucket, Prefix="kestrel-air/"))
attempt("kestrel-air", "list kestrel/", lambda c: c.list_objects_v2(Bucket=bucket, Prefix="kestrel/"))
