import os

import boto3

bucket = os.environ["BUCKET"]
webhook_url = os.environ["WEBHOOK_URL"]
s3 = boto3.client("s3")
sns = boto3.client("sns")

# TODO: create a topic that pushes to the webhook (attribute "push-endpoint")
# TODO: notify it of new objects whose key starts with images/ and ends with .jpg
