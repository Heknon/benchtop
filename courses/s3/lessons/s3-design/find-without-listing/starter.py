import json
import os

import boto3

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")
INDEX_KEY = "index/invoices.json"


def build_index():
    # TODO: walk invoices/ once and store {invoice id: object key} as JSON at INDEX_KEY.
    pass


def load_index():
    # TODO: read the index back from the store.
    return {}


def lookup(index, invoice_id):
    # The old way: walk the listing until a key ends with the invoice id.
    # TODO: find the key in the index instead.
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix="invoices/"):
        for obj in page.get("Contents", []):
            if obj["Key"].endswith(f"/{invoice_id}.json"):
                return json.loads(s3.get_object(Bucket=bucket, Key=obj["Key"])["Body"].read())
    return None


build_index()
index = load_index()
ids = open("lookups.txt").read().split()
found = [inv for inv in (lookup(index, i) for i in ids) if inv]
print(json.dumps({"found": len(found), "total_cents": sum(int(inv["amount_cents"]) for inv in found)}))
