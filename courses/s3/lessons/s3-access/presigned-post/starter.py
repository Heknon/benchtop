import json
import os

import boto3

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")

APP_ORIGIN = "https://app.docshare.test"

# The form for the web app's photo upload. It worked in the demo...
post = s3.generate_presigned_post(
    Bucket=bucket,
    Key="uploads/${filename}",
    Conditions=[
        ["starts-with", "$Content-Type", ""],  # the browser sends a Content-Type field; this accepts any
        # TODO: limit the size (1 byte to 1 MiB) and accept images only
    ],
    ExpiresIn=300,
)
print(json.dumps(post))

# TODO: let the web app's origin (and only it) POST to the bucket from a browser
