---
title: Reacting to new objects
summary: Get an event for every new `.jpg` under `images/`, pushed to a webhook, instead of polling the bucket.
kind: code
minutes: 8
stage: failure
sources:
- "target/botocore/data/s3/service-2.json#PutBucketNotificationConfiguration"
- "target/botocore/data/sns/service-2.json#CreateTopic"
concepts: [notifications]
assumes: [Your first object]
runtime: {timeout: 30}
s3:
  webhook: true
  buckets:
  - name: data
checks:
- id: events
  type: webhook
  title: The webhook receives exactly the new `.jpg` files under `images/`
  uploads: [images/cat.jpg, images/raw/dog.jpg, images/cat.png, docs/scan.jpg, thumbnails/images/cat.jpg]
  keys: [images/cat.jpg, images/raw/dog.jpg]
  wait_s: 8
  hint: Filter rules `prefix` and `suffix` both apply, and both compare with the whole key from its start (prefix) or its end (suffix).
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "Topics are created with the SNS API on the same endpoint: `boto3.client('sns')`."
- "`sns.create_topic(Name=..., Attributes={'push-endpoint': webhook_url})` returns the `TopicArn` to use in the bucket's configuration."
- "Filter: `{'Key': {'FilterRules': [{'Name': 'prefix', 'Value': 'images/'}, {'Name': 'suffix', 'Value': '.jpg'}]}}`."
---

A thumbnail service needs to know whenever a new image arrives. Polling
`ListObjectsV2` every few seconds burns listing requests, introduces lag, and
collapses as the bucket grows—walking a million keys takes 1,000 serial listing
requests per poll.

**Bucket notifications** invert the pattern so the store pushes events to you:

```text
1. sns.create_topic(push-endpoint=URL) --> TopicArn
2. put_bucket_notification_configuration(TopicArn, Filter)
3. PUT images/cat.jpg --> filter match --> POST webhook
```

Events include `s3:ObjectCreated:*` (any `PUT`, `POST`, `CopyObject`, or
completed multipart upload) and `s3:ObjectRemoved:*`.

## Destinations and filtering

The bucket notification schema is portable across stores, while topic creation
is store-specific:

| Store | Destinations |
|---|---|
| AWS S3 | SNS topics, SQS queues, Lambda functions, EventBridge |
| Ceph RGW | topics created via RGW's SNS-compatible API (same endpoint as S3: `boto3.client("sns")`), pushing to HTTP, AMQP, or Kafka |
| StorageGRID | SNS-style endpoints (HTTP, Kafka, AWS SNS) configured per bucket |

Filter rules let you trigger only on matching prefixes and suffixes:

```python
"Filter": {
    "Key": {
        "FilterRules": [
            {"Name": "prefix", "Value": "uploads/"},
            {"Name": "suffix", "Value": ".pdf"},
        ]
    }
}
```

Both `prefix` and `suffix` apply together (AND) against the full key string.

## Delivery is at least once

Notifications can arrive out of order or more than once after a retry. Treat
them as a "go check this key" trigger rather than an exact ledger: make your
consumer idempotent.

## The task

Configure the `data` bucket so every new object whose key **starts with
`images/` and ends with `.jpg`** triggers a notification to `WEBHOOK_URL`, and
nothing else does:

1. Create an SNS topic via `boto3.client("sns")` (it uses the lab's endpoint
   automatically) with `Attributes={"push-endpoint": webhook_url}`. Because
   topic names share one namespace on the gateway, include your bucket name
   (for example, `f"{bucket}-images"`).
2. Attach a `TopicConfigurations` notification to `data` for
   `s3:ObjectCreated:*` with prefix and suffix filter rules.

The checker uploads five test objects (some matching, some not) and verifies
that the webhook receives only `images/cat.jpg` and `images/raw/dog.jpg`.
