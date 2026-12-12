import json
import os

import boto3
from botocore.exceptions import ClientError

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")

policy = json.loads(s3.get_bucket_policy(Bucket=bucket)["Policy"])
for st in policy["Statement"]:
    print(st.get("Sid"), st["Effect"], st.get("Principal") or {"NotPrincipal": st.get("NotPrincipal")}, st["Action"], st["Resource"])

# TODO: the peer cannot read shared/ any more. Fix the statement that blocks it,
# keep deletes refused for everyone but the owner, and put the policy back.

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
