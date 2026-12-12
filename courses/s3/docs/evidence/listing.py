"""Evidence: listing semantics and cost. 1000-key pages, prefix/delimiter, "folder" markers, time to list N keys."""
import time, boto3
from concurrent.futures import ThreadPoolExecutor
from botocore.config import Config
from rgwadmin import E
s3 = boto3.client("s3", endpoint_url=E, aws_access_key_id="AKALICE", aws_secret_access_key="SKALICE", region_name="us-east-1",
                  config=Config(s3={"addressing_style": "path"}, max_pool_connections=32))
B = f"list-ev-{int(time.time())}"; s3.create_bucket(Bucket=B)
keys = [f"tenants/t{t:02d}/invoices/2026/{m:02d}/inv-{i:05d}.json" for t in range(10) for m in (1, 2, 3) for i in range(100)]
t0 = time.time()
with ThreadPoolExecutor(32) as ex: list(ex.map(lambda k: s3.put_object(Bucket=B, Key=k, Body=b"{}"), keys))
print(f"put {len(keys)} objects with 32 threads in {time.time()-t0:.1f}s")
s3.put_object(Bucket=B, Key="tenants/t00/empty-folder/", Body=b"")
r = s3.list_objects_v2(Bucket=B); print("one call: KeyCount", r["KeyCount"], "IsTruncated", r["IsTruncated"])
r = s3.list_objects_v2(Bucket=B, MaxKeys=5000); print("MaxKeys=5000: KeyCount", r["KeyCount"])
t0 = time.time(); n = pages = 0
for p in s3.get_paginator("list_objects_v2").paginate(Bucket=B): n += p["KeyCount"]; pages += 1
print(f"full listing: {n} keys in {pages} pages, {time.time()-t0:.2f}s")
t0 = time.time(); r = s3.list_objects_v2(Bucket=B, Prefix="tenants/t03/invoices/2026/02/")
print(f"prefix listing: {r['KeyCount']} keys, {time.time()-t0:.3f}s")
r = s3.list_objects_v2(Bucket=B, Prefix="tenants/", Delimiter="/"); print("delimiter at tenants/: prefixes", len(r["CommonPrefixes"]), "keys", r["KeyCount"])
r = s3.list_objects_v2(Bucket=B, Prefix="tenants/t00/", Delimiter="/")
print("t00 children:", [p["Prefix"] for p in r.get("CommonPrefixes", [])], [c["Key"] for c in r.get("Contents", [])])
r = s3.list_objects_v2(Bucket=B, Prefix="tenants/t00/empty-folder/"); print("empty folder lists itself:", [c["Key"] for c in r["Contents"]])
r = s3.list_objects_v2(Bucket=B, Prefix="tenants/t0", Delimiter="/"); print("prefix 'tenants/t0' (no slash) delimiter: ", len(r.get("CommonPrefixes", [])), "groups")
r = s3.list_objects_v2(Bucket=B, StartAfter="tenants/t09/invoices/2026/03/inv-00095.json"); print("StartAfter: ", [c["Key"] for c in r["Contents"]])
try: s3.head_object(Bucket=B, Key="tenants/t00/invoices/")
except Exception as e: print("HEAD on a 'folder' that has no marker:", e.response["Error"]["Code"])
