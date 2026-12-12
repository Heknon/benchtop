import os

import boto3

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")

s3.put_object(Bucket=bucket, Key="hello.txt", Body=b"hello, object storage")
body = s3.get_object(Bucket=bucket, Key="hello.txt")["Body"].read()
print(body.decode())
