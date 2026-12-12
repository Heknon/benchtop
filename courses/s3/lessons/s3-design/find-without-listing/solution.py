import json
import os

import boto3

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")
INDEX_KEY = "index/invoices.json"


def build_index():
    """One pass over the old layout: invoice id -> object key, stored at a key everyone can compute."""
    index = {}
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix="invoices/"):
        for obj in page.get("Contents", []):
            invoice_id = obj["Key"].rsplit("/", 1)[-1].removesuffix(".json")
            index[invoice_id] = obj["Key"]
    s3.put_object(Bucket=bucket, Key=INDEX_KEY, Body=json.dumps(index).encode(), ContentType="application/json")


def load_index():
    return json.loads(s3.get_object(Bucket=bucket, Key=INDEX_KEY)["Body"].read())


def lookup(index, invoice_id):
    key = index.get(invoice_id)
    if key is None:
        return None
    return json.loads(s3.get_object(Bucket=bucket, Key=key)["Body"].read())


build_index()
index = load_index()
ids = open("lookups.txt").read().split()
found = [inv for inv in (lookup(index, i) for i in ids) if inv]
print(json.dumps({"found": len(found), "total_cents": sum(int(inv["amount_cents"]) for inv in found)}))
