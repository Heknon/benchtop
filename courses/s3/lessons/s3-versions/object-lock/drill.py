"""The drill: what a bad night looks like. Do not change this file.

1. A cleanup job with a bug deletes every version of every object in the bucket.
2. An administrator, told the contract is "obsolete", deletes its versions with
   the governance bypass, a permission that overrides GOVERNANCE retention.
"""
from botocore.exceptions import ClientError


def all_versions(s3, bucket, prefix=""):
    out = []
    for page in s3.get_paginator("list_object_versions").paginate(Bucket=bucket, Prefix=prefix):
        out += page.get("Versions", [])
    return out


def try_delete(s3, bucket, v, **kw):
    try:
        s3.delete_object(Bucket=bucket, Key=v["Key"], VersionId=v["VersionId"], **kw)
        print(f"  DELETED  {v['Key']} {v['VersionId'][:8]}...")
    except ClientError as e:
        print(f"  refused  {v['Key']} {v['VersionId'][:8]}...: {e.response['Error'].get('Message') or e.response['Error']['Code']}")


def run(s3, bucket):
    print("drill 1: cleanup job deletes every version")
    for v in all_versions(s3, bucket):
        try_delete(s3, bucket, v)
    print("drill 2: administrator deletes contracts/ with the governance bypass")
    for v in all_versions(s3, bucket, "contracts/"):
        try_delete(s3, bucket, v, BypassGovernanceRetention=True)
