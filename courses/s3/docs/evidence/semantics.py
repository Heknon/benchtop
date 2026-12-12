"""Evidence: error codes, delete semantics, concurrency, quotas, SSE-C, presigned PUT binding, public reads, metadata."""
import json, time, threading, hashlib, urllib.request, boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from rgwadmin import admin, E
def cli(ak, sk): return boto3.client("s3", endpoint_url=E, aws_access_key_id=ak, aws_secret_access_key=sk, region_name="us-east-1", config=Config(s3={"addressing_style": "path"}))
a, b = cli("AKALICE", "SKALICE"), cli("AKBOB", "SKBOB")
B = f"sem-ev-{int(time.time())}"; a.create_bucket(Bucket=B); a.put_object(Bucket=B, Key="there.txt", Body=b"x")
def code(f):
    try: f(); return "OK"
    except ClientError as e: return f"{e.response['ResponseMetadata']['HTTPStatusCode']} {e.response['Error']['Code']}"
print("owner GET missing key:", code(lambda: a.get_object(Bucket=B, Key="missing.txt")))
print("owner HEAD missing key:", code(lambda: a.head_object(Bucket=B, Key="missing.txt")))
a.put_bucket_policy(Bucket=B, Policy=json.dumps({"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": {"AWS": ["arn:aws:iam:::user/bob"]}, "Action": "s3:GetObject", "Resource": f"arn:aws:s3:::{B}/*"}]}))
print("bob (GetObject only) GET missing key:", code(lambda: b.get_object(Bucket=B, Key="missing.txt")))
a.put_bucket_policy(Bucket=B, Policy=json.dumps({"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": {"AWS": ["arn:aws:iam:::user/bob"]}, "Action": ["s3:GetObject", "s3:ListBucket"], "Resource": [f"arn:aws:s3:::{B}/*", f"arn:aws:s3:::{B}"]}]}))
print("bob (GetObject+ListBucket) GET missing key:", code(lambda: b.get_object(Bucket=B, Key="missing.txt")))
print("GET missing bucket:", code(lambda: a.get_object(Bucket=B + "-nope", Key="k")))
print("DELETE missing key:", a.delete_object(Bucket=B, Key="never-existed")["ResponseMetadata"]["HTTPStatusCode"])
r = a.delete_objects(Bucket=B, Delete={"Objects": [{"Key": "there.txt"}, {"Key": "ghost"}]}); print("DeleteObjects deleted:", [d["Key"] for d in r.get("Deleted", [])], "errors:", r.get("Errors", []))
print("DeleteObjects 1001 keys:", code(lambda: a.delete_objects(Bucket=B, Delete={"Objects": [{"Key": f"k{i}"} for i in range(1001)]})))
# concurrent writers: last writer wins, no merge, no error
res = []
def w(i): a.put_object(Bucket=B, Key="counter.json", Body=json.dumps({"writer": i}).encode()); res.append(i)
ts = [threading.Thread(target=w, args=(i,)) for i in range(8)]; [t.start() for t in ts]; [t.join() for t in ts]
print("8 concurrent PUTs: all succeeded =", len(res) == 8, "; final body =", a.get_object(Bucket=B, Key="counter.json")["Body"].read())
etag = a.head_object(Bucket=B, Key="counter.json")["ETag"]
print("PUT If-Match current etag:", code(lambda: a.put_object(Bucket=B, Key="counter.json", Body=b"{}", IfMatch=etag)))
print("PUT If-Match stale etag:", code(lambda: a.put_object(Bucket=B, Key="counter.json", Body=b"{}", IfMatch=etag)))
print("PUT If-None-Match * on existing:", code(lambda: a.put_object(Bucket=B, Key="counter.json", Body=b"{}", IfNoneMatch="*")))
# metadata is immutable; change it with copy-in-place
a.put_object(Bucket=B, Key="doc.txt", Body=b"hi", ContentType="application/octet-stream")
a.copy_object(Bucket=B, Key="doc.txt", CopySource={"Bucket": B, "Key": "doc.txt"}, MetadataDirective="REPLACE", ContentType="text/plain", Metadata={"owner": "billing"})
h = a.head_object(Bucket=B, Key="doc.txt"); print("after copy-in-place:", h["ContentType"], h["Metadata"])
print("copy-in-place without REPLACE:", code(lambda: a.copy_object(Bucket=B, Key="doc.txt", CopySource={"Bucket": B, "Key": "doc.txt"})))
# ETag of single-part = MD5; of multipart = md5-of-md5s + "-N"
print("single-part ETag == md5:", a.head_object(Bucket=B, Key="doc.txt")["ETag"].strip('"') == hashlib.md5(b"hi").hexdigest())
# SSE-C: lose the key, lose the object
key = "0123456789abcdef0123456789abcdef"
a.put_object(Bucket=B, Key="secret.bin", Body=b"payroll", SSECustomerAlgorithm="AES256", SSECustomerKey=key)
print("SSE-C GET with key:", a.get_object(Bucket=B, Key="secret.bin", SSECustomerAlgorithm="AES256", SSECustomerKey=key)["Body"].read())
print("SSE-C GET without key:", code(lambda: a.get_object(Bucket=B, Key="secret.bin")))
print("SSE-C GET wrong key:", code(lambda: a.get_object(Bucket=B, Key="secret.bin", SSECustomerAlgorithm="AES256", SSECustomerKey="f" * 32)))
# presigned PUT: the signature binds method, key and signed headers
u = a.generate_presigned_url("put_object", Params={"Bucket": B, "Key": "upload.png", "ContentType": "image/png"}, ExpiresIn=60)
def put(url, ctype, data=b"png"):
    req = urllib.request.Request(url, data=data, method="PUT", headers={"Content-Type": ctype})
    try: return urllib.request.urlopen(req).status
    except urllib.error.HTTPError as e: return e.code
print("presigned PUT right content-type:", put(u, "image/png"))
print("presigned PUT wrong content-type:", put(u, "text/html"))
try: urllib.request.urlopen(u); print("presigned PUT URL used for GET: 200")
except urllib.error.HTTPError as e: print("presigned PUT URL used for GET:", e.code)
try: a.generate_presigned_url("get_object", Params={"Bucket": B, "Key": "doc.txt"}, ExpiresIn=8 * 24 * 3600); print("presign 8 days: URL generated client-side (no server call)")
except Exception as e: print("presign 8 days:", e)
u8 = a.generate_presigned_url("get_object", Params={"Bucket": B, "Key": "doc.txt"}, ExpiresIn=8 * 24 * 3600)
try: print("presign 8 days GET:", urllib.request.urlopen(u8).status)
except urllib.error.HTTPError as e: print("presign 8 days GET:", e.code)
# anonymous read through a public bucket policy
anon_url = f"{E}/{B}/doc.txt"
try: urllib.request.urlopen(anon_url)
except urllib.error.HTTPError as e: print("anonymous GET, private bucket:", e.code)
a.put_bucket_policy(Bucket=B, Policy=json.dumps({"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": "*", "Action": "s3:GetObject", "Resource": f"arn:aws:s3:::{B}/*"}]}))
print("anonymous GET, Principal * policy:", urllib.request.urlopen(anon_url).status)
