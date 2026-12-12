import json
import os

import boto3

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")


def as_prefix(folder):
    # "reports/2026" would also match "reports/2026-old/...": end the prefix with the delimiter.
    return folder.rstrip("/") + "/"


def subfolders(folder):
    """The "folders" directly inside folder: the common prefixes one level down."""
    out = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=as_prefix(folder), Delimiter="/"):
        out += [p["Prefix"] for p in page.get("CommonPrefixes", [])]
    return out


def files(folder):
    """The objects directly inside folder, without zero-byte folder markers."""
    out = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=as_prefix(folder), Delimiter="/"):
        out += [o["Key"] for o in page.get("Contents", []) if not o["Key"].endswith("/")]
    return out


def count_objects(folder):
    """Every real object anywhere under folder (no delimiter: the whole subtree)."""
    n = 0
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=as_prefix(folder)):
        n += sum(1 for o in page.get("Contents", []) if not o["Key"].endswith("/"))
    return n


folder = "reports/2026"
print(json.dumps({"subfolders": subfolders(folder), "files": files(folder), "objects": count_objects(folder)}))
