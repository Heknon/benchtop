import os

import boto3

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")

# TODO: create a presigned GET URL for invoices/INV-1042.pdf that expires in 20 seconds
# TODO: print it on a line of its own
