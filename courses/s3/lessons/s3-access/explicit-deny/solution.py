import json
import os

import boto3
from botocore.exceptions import ClientError

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")

policy = json.loads(s3.get_bucket_policy(Bucket=bucket)["Policy"])
for st in policy["Statement"]:
    print(st.get("Sid"), st["Effect"], st.get("Principal") or {"NotPrincipal": st.get("NotPrincipal")}, st["Action"], st["Resource"])

# The Deny was meant to stop deletes, but s3:* matches every action, reads included.
for st in policy["Statement"]:
    if st.get("Sid") == "NoDeletesExceptOwner":
        st["Action"] = ["s3:DeleteObject", "s3:DeleteObjectVersion"]
s3.put_bucket_policy(Bucket=bucket, Policy=json.dumps(policy))

# Try it as the peer.
peer = boto3.client("s3", aws_access_key_id=os.environ["PEER_ACCESS_KEY_ID"], aws_secret_access_key=os.environ["PEER_SECRET_ACCESS_KEY"])
for what, call in [
    ("read shared/handbook.md", lambda: peer.get_object(Bucket=bucket, Key="shared/handbook.md")),
    ("delete shared/holidays-2027.csv", lambda: peer.delete_object(Bucket=bucket, Key="shared/holidays-2027.csv")),
]:
    try:
        call()
        print("peer can", what)
    except ClientError as e:
        print("peer cannot", what, e.response["Error"]["Code"])
