import os

import boto3

bucket = os.environ["BUCKET"]

# TODO: create an S3 client (no arguments: it reads the environment)
# TODO: write "hello, object storage" to the key hello.txt
# TODO: read it back and print the body as text
