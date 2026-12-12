import json
import os

import boto3

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")


def subfolders(folder):
    """The "folders" directly inside folder."""
    # TODO: this also returns folders that are not inside `folder`.
    r = s3.list_objects_v2(Bucket=bucket, Prefix=folder, Delimiter="/")
    return [p["Prefix"] for p in r.get("CommonPrefixes", [])]


def files(folder):
    """The objects directly inside folder (not in its subfolders)."""
    # TODO: this finds nothing, and should not count folder markers as files.
    r = s3.list_objects_v2(Bucket=bucket, Prefix=folder, Delimiter="/")
    return [o["Key"] for o in r.get("Contents", [])]


def count_objects(folder):
    """Every object anywhere under folder."""
    # TODO: KeyCount is not what it looks like, and the prefix is too loose.
    r = s3.list_objects_v2(Bucket=bucket, Prefix=folder)
    return r["KeyCount"]


folder = "reports/2026"
print(json.dumps({"subfolders": subfolders(folder), "files": files(folder), "objects": count_objects(folder)}))
