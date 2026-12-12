import json
import os

import boto3

bucket = os.environ["BUCKET"]
s3 = boto3.client("s3")

APP_ORIGIN = "https://app.docshare.test"

# The form for the web app's photo upload.
post = s3.generate_presigned_post(
    Bucket=bucket,
    Key="uploads/${filename}",  # boto3 adds ["starts-with", "$key", "uploads/"] for ${filename}
    Conditions=[
        ["starts-with", "$Content-Type", "image/"],
        ["content-length-range", 1, 1024 * 1024],
    ],
    ExpiresIn=300,
)
print(json.dumps(post))

# Browsers may only POST to the store from the web app's origin.
s3.put_bucket_cors(
    Bucket=bucket,
    CORSConfiguration={
        "CORSRules": [
            {
                "AllowedOrigins": [APP_ORIGIN],
                "AllowedMethods": ["POST"],
                "AllowedHeaders": ["*"],
                "MaxAgeSeconds": 600,
            }
        ]
    },
)
