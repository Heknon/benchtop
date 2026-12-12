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

A thumbnail service needs to know when a new image arrives. The tempting
answer is to list the bucket every few seconds and compare. That costs a
listing request (or many) per poll, finds new objects late, and gets slower as
the bucket grows: a bucket with a million keys needs a thousand listing
requests to walk once.

The store can tell you instead. A **bucket notification** says: when an event
of this kind happens to a key matching this filter, send a message to this
destination. Events include `s3:ObjectCreated:*` (any PUT, POST, copy or
completed multipart upload) and `s3:ObjectRemoved:*`.

Where the message goes differs by store, and this is the least portable corner
of S3:

| Store | Destinations |
|---|---|
| AWS S3 | SNS topics, SQS queues, Lambda functions, EventBridge |
| Ceph RGW | topics created through RGW's SNS-compatible API, pushing to HTTP, AMQP or Kafka endpoints |
| StorageGRID | SNS-style endpoints (HTTP, Kafka, AWS SNS) configured per bucket |

The bucket's notification configuration has the same shape everywhere; only
the topic you point it at is created differently.

### Delivery is at least once

Notifications can arrive late, and a consumer can see the same event twice
(after a retry). They are a trigger to look, not a ledger: a robust consumer
fetches the object and is idempotent. Persistent topics on RGW (`persistent:
true`) queue events and retry delivery; the lab's topics push immediately.

### The task

Configure the `data` bucket so that a new object whose key **starts with
`images/` and ends with `.jpg`** is announced to the webhook in `WEBHOOK_URL`,
and nothing else is. On this gateway:

1. create a topic with the SNS API, with the attribute `push-endpoint` set to
   `WEBHOOK_URL`. Topic names share one namespace on the gateway, so name it
   after your bucket, such as `<bucket>-images`;
2. put a notification configuration on the bucket with a topic configuration
   for `s3:ObjectCreated:*` and filter rules for the prefix and suffix.

After your program ends, the checker uploads five objects, some matching and
some not, and looks at what the webhook received.
