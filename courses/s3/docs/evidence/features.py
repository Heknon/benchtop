"""Evidence: which S3 features RGW 19.2.3 (RADOS backend) supports, and how it answers.
OK = call succeeded; FAIL = error, which is often the correct S3 behaviour (304, EntityTooSmall, BadDigest, AccessDenied)."""
import boto3, json, time, io, hashlib, urllib.request
from botocore.config import Config
from botocore.exceptions import ClientError
E="http://localhost:7480"
def cli(ak,sk,**kw): return boto3.client("s3",endpoint_url=E,aws_access_key_id=ak,aws_secret_access_key=sk,region_name="us-east-1",config=Config(s3={"addressing_style":"path"},**kw))
a=cli("AKALICE","SKALICE"); b=cli("AKBOB","SKBOB")
def t(name,f):
    try: r=f(); print("OK  ",name, (str(r)[:110] if r is not None else ""))
    except Exception as e: print("FAIL",name,type(e).__name__,str(e)[:150])
t("create",lambda:a.create_bucket(Bucket="pb1-078519") and None)
t("put",lambda:a.put_object(Bucket="pb1-078519",Key="logs/2026/01/a.txt",Body=b"hello",Metadata={"team":"x"},ContentType="text/plain")["ETag"])
for k in ["logs/2026/01/b.txt","logs/2026/02/c.txt","img/x.png","top.txt"]: a.put_object(Bucket="pb1-078519",Key=k,Body=b"z"*10)
t("list delim",lambda:[p["Prefix"] for p in a.list_objects_v2(Bucket="pb1-078519",Delimiter="/")["CommonPrefixes"]])
t("list prefix delim",lambda:[p["Prefix"] for p in a.list_objects_v2(Bucket="pb1-078519",Prefix="logs/",Delimiter="/")["CommonPrefixes"]])
t("list paging",lambda:(lambda r:(r["IsTruncated"],r.get("NextContinuationToken") is not None))(a.list_objects_v2(Bucket="pb1-078519",MaxKeys=2)))
t("head meta",lambda:a.head_object(Bucket="pb1-078519",Key="logs/2026/01/a.txt")["Metadata"])
t("range",lambda:a.get_object(Bucket="pb1-078519",Key="logs/2026/01/a.txt",Range="bytes=1-3")["Body"].read())
t("cond get 304",lambda:a.get_object(Bucket="pb1-078519",Key="top.txt",IfNoneMatch=a.head_object(Bucket="pb1-078519",Key="top.txt")["ETag"]))
t("if-none-match put *",lambda:a.put_object(Bucket="pb1-078519",Key="top.txt",Body=b"x",IfNoneMatch="*"))
t("copy",lambda:a.copy_object(Bucket="pb1-078519",Key="copy.txt",CopySource="pb1-078519/top.txt")["CopyObjectResult"]["ETag"])
def mpu():
    m=a.create_multipart_upload(Bucket="pb1-078519",Key="big.bin")
    parts=[]
    for i in (1,2):
        r=a.upload_part(Bucket="pb1-078519",Key="big.bin",UploadId=m["UploadId"],PartNumber=i,Body=b"a"*(5*1024*1024))
        parts.append({"PartNumber":i,"ETag":r["ETag"]})
    return a.complete_multipart_upload(Bucket="pb1-078519",Key="big.bin",UploadId=m["UploadId"],MultipartUpload={"Parts":parts})["ETag"]
t("multipart",mpu)
t("mpu small part",lambda:(lambda m:(a.upload_part(Bucket="pb1-078519",Key="s",UploadId=m["UploadId"],PartNumber=1,Body=b"a"),a.upload_part(Bucket="pb1-078519",Key="s",UploadId=m["UploadId"],PartNumber=2,Body=b"a"),a.complete_multipart_upload(Bucket="pb1-078519",Key="s",UploadId=m["UploadId"],MultipartUpload={"Parts":[{"PartNumber":1,"ETag":a.list_parts(Bucket="pb1-078519",Key="s",UploadId=m["UploadId"])["Parts"][0]["ETag"]},{"PartNumber":2,"ETag":a.list_parts(Bucket="pb1-078519",Key="s",UploadId=m["UploadId"])["Parts"][1]["ETag"]}]})))(a.create_multipart_upload(Bucket="pb1-078519",Key="s")))
t("list uploads",lambda:a.create_multipart_upload(Bucket="pb1-078519",Key="orphan") and len(a.list_multipart_uploads(Bucket="pb1-078519").get("Uploads",[])))
t("checksum sha256",lambda:a.put_object(Bucket="pb1-078519",Key="ck",Body=b"abc",ChecksumAlgorithm="SHA256").get("ChecksumSHA256"))
t("checksum crc32",lambda:a.put_object(Bucket="pb1-078519",Key="ck2",Body=b"abc",ChecksumAlgorithm="CRC32").get("ChecksumCRC32"))
t("content-md5 bad",lambda:a.put_object(Bucket="pb1-078519",Key="md",Body=b"abc",ContentMD5="AAAAAAAAAAAAAAAAAAAAAA=="))
t("tagging",lambda:a.put_object_tagging(Bucket="pb1-078519",Key="top.txt",Tagging={"TagSet":[{"Key":"k","Value":"v"}]}) and a.get_object_tagging(Bucket="pb1-078519",Key="top.txt")["TagSet"])
# versioning
a.create_bucket(Bucket="vb1-078519")
t("versioning on",lambda:a.put_bucket_versioning(Bucket="vb1-078519",VersioningConfiguration={"Status":"Enabled"}) and a.get_bucket_versioning(Bucket="vb1-078519")["Status"])
for i in range(3): a.put_object(Bucket="vb1-078519",Key="doc",Body=str(i).encode())
a.delete_object(Bucket="vb1-078519",Key="doc")
t("versions",lambda:(len(a.list_object_versions(Bucket="vb1-078519")["Versions"]),len(a.list_object_versions(Bucket="vb1-078519").get("DeleteMarkers",[]))))
t("get after delete",lambda:a.get_object(Bucket="vb1-078519",Key="doc"))
t("get old version",lambda:a.get_object(Bucket="vb1-078519",Key="doc",VersionId=a.list_object_versions(Bucket="vb1-078519")["Versions"][-1]["VersionId"])["Body"].read())
# policy
t("bob denied",lambda:b.get_object(Bucket="pb1-078519",Key="top.txt"))
pol={"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"AWS":["arn:aws:iam:::user/bob"]},"Action":["s3:GetObject"],"Resource":["arn:aws:s3:::pb1-078519/logs/*"]}]}
t("put policy",lambda:a.put_bucket_policy(Bucket="pb1-078519",Policy=json.dumps(pol)))
t("bob allowed logs",lambda:b.get_object(Bucket="pb1-078519",Key="logs/2026/01/a.txt")["Body"].read())
t("bob denied top",lambda:b.get_object(Bucket="pb1-078519",Key="top.txt"))
pol2={"Version":"2012-10-17","Statement":[pol["Statement"][0],{"Effect":"Deny","Principal":"*","Action":"s3:*","Resource":["arn:aws:s3:::pb1-078519","arn:aws:s3:::pb1-078519/*"],"Condition":{"Bool":{"aws:SecureTransport":"false"}}}]}
t("deny insecure policy",lambda:a.put_bucket_policy(Bucket="pb1-078519",Policy=json.dumps(pol2)))
t("alice after deny-http",lambda:a.get_object(Bucket="pb1-078519",Key="top.txt"))
a.delete_bucket_policy(Bucket="pb1-078519")
t("public-access-block",lambda:a.put_public_access_block(Bucket="pb1-078519",PublicAccessBlockConfiguration={"BlockPublicAcls":True,"IgnorePublicAcls":True,"BlockPublicPolicy":True,"RestrictPublicBuckets":True}))
t("anon read",lambda:urllib.request.urlopen(E+"/pb1-078519/top.txt").status)
# presign
u=a.generate_presigned_url("get_object",Params={"Bucket":"pb1-078519","Key":"top.txt"},ExpiresIn=2)
t("presign get",lambda:urllib.request.urlopen(u).read())
time.sleep(3)
t("presign expired",lambda:urllib.request.urlopen(u).read())
t("presign post",lambda:a.generate_presigned_post("pb1-078519","up.txt",Conditions=[["content-length-range",1,10]],ExpiresIn=60)["fields"].keys())
# sse
t("sse-c",lambda:a.put_object(Bucket="pb1-078519",Key="enc",Body=b"s",SSECustomerAlgorithm="AES256",SSECustomerKey="k"*32))
t("sse-s3",lambda:a.put_object(Bucket="pb1-078519",Key="enc2",Body=b"s",ServerSideEncryption="AES256"))
t("cors",lambda:a.put_bucket_cors(Bucket="pb1-078519",CORSConfiguration={"CORSRules":[{"AllowedMethods":["GET"],"AllowedOrigins":["*"]}]}))
t("object lock bucket",lambda:a.create_bucket(Bucket="lkb-078519",ObjectLockEnabledForBucket=True))
t("lock retention",lambda:a.put_object_lock_configuration(Bucket="lkb-078519",ObjectLockConfiguration={"ObjectLockEnabled":"Enabled","Rule":{"DefaultRetention":{"Mode":"GOVERNANCE","Days":1}}}))
t("lock delete version",lambda:(a.put_object(Bucket="lkb-078519",Key="x",Body=b"1"),a.delete_object(Bucket="lkb-078519",Key="x",VersionId=a.list_object_versions(Bucket="lkb-078519")["Versions"][0]["VersionId"])))
t("notification",lambda:a.get_bucket_notification_configuration(Bucket="pb1-078519"))
t("storage class",lambda:a.put_object(Bucket="pb1-078519",Key="sc",Body=b"s",StorageClass="STANDARD_IA"))
# lifecycle
a.create_bucket(Bucket="lcb-078519")
for k in ["tmp/a","tmp/b","keep/c"]: a.put_object(Bucket="lcb-078519",Key=k,Body=b"x")
t("put lc",lambda:a.put_bucket_lifecycle_configuration(Bucket="lcb-078519",LifecycleConfiguration={"Rules":[{"ID":"tmp","Status":"Enabled","Filter":{"Prefix":"tmp/"},"Expiration":{"Days":1}},{"ID":"mpu","Status":"Enabled","Filter":{"Prefix":""},"AbortIncompleteMultipartUpload":{"DaysAfterInitiation":1}}]}))
print("lc start",time.ctime())
