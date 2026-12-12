import json
import os

import boto3

bucket = os.environ["BUCKET"]
webhook_url = os.environ["WEBHOOK_URL"]
s3 = boto3.client("s3")
sns = boto3.client("sns")

topic_arn = sns.create_topic(Name=f"{bucket}-images", Attributes={"push-endpoint": webhook_url})["TopicArn"]

s3.put_bucket_notification_configuration(
    Bucket=bucket,
    NotificationConfiguration={
        "TopicConfigurations": [
            {
                "Id": "new-jpegs",
                "TopicArn": topic_arn,
                "Events": ["s3:ObjectCreated:*"],
                "Filter": {"Key": {"FilterRules": [{"Name": "prefix", "Value": "images/"}, {"Name": "suffix", "Value": ".jpg"}]}},
            }
        ]
    },
)
print(json.dumps(s3.get_bucket_notification_configuration(Bucket=bucket)["TopicConfigurations"], indent=2))
