import json
import os

import boto3

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")


def upload_export(month: str) -> None:
    """The nightly export job's upload: no ACL, so the object is private to the owner."""
    key = f"exports/customers-{month}.csv"
    s3.put_object(Bucket=bucket, Key=key, Body=f"customer,email\n{month},someone@shop.test\n".encode())
    print("uploaded", key)


# History: last month's job ran exactly like this. Leave it as it is.
s3.put_object(Bucket=bucket, Key="exports/customers-2026-11.csv", Body=b"customer,email\n2026-11,someone@shop.test\n", ACL="public-read")

# 1. Drop every statement that grants access to everyone.
policy = json.loads(s3.get_bucket_policy(Bucket=bucket)["Policy"])
policy["Statement"] = [st for st in policy["Statement"] if st.get("Principal") not in ("*", {"AWS": "*"}, {"AWS": ["*"]})]
s3.put_bucket_policy(Bucket=bucket, Policy=json.dumps(policy))

# 2. Reset public ACLs on existing objects.
ALL_USERS = "http://acs.amazonaws.com/groups/global/AllUsers"
for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket):
    for obj in page.get("Contents", []):
        grants = s3.get_object_acl(Bucket=bucket, Key=obj["Key"])["Grants"]
        if any(g["Grantee"].get("URI") == ALL_USERS for g in grants):
            s3.put_object_acl(Bucket=bucket, Key=obj["Key"], ACL="private")
            print("made private:", obj["Key"])

# 3. A second line of defence. Not BlockPublicAcls: on this store it refuses every PUT.
s3.put_public_access_block(
    Bucket=bucket,
    PublicAccessBlockConfiguration={"BlockPublicAcls": False, "IgnorePublicAcls": True, "BlockPublicPolicy": True, "RestrictPublicBuckets": True},
)

# Tonight's job.
upload_export("2026-12")
