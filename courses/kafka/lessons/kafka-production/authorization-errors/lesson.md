---
title: Authorization errors
summary: Read the authorization errors a billing job gets, list what its user may touch, and fix the job to stay inside its prefixed ACLs.
kind: task
stage: failure
minutes: 8
concepts: [authorization]
assumes: [Connecting with TLS and SASL]
sources:
  - target/kafka_2.13-4.3.2/bin/kafka-acls.sh
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/protocol/Errors.java
kafka:
  topics:
    - {name: invoices, partitions: 3}
  groups: [billing]
runtime: {timeout: 90}
hints:
  - "Read the exception names: which resource does each one say you may not use?"
  - "`kafka-acls.sh --list --principal User:<you>` shows what this user is allowed. Compare the resource names there with the ones the job uses."
  - The consumer needs rights on two resources, the topic and the group. Fixing one shows the next error.
checks:
  - id: listed
    type: output
    title: The script listed this user's ACLs
    regex: "principal=User:run-[0-9a-f]+, host=\\*, operation=ALL, permissionType=ALLOW"
    fail: "The output has no ACL listing for this run's user. `kafka-acls.sh --list` with `--principal` prints one."
    pass: "The script listed the user's ACLs: ALL on resources under the run's prefix."
  - id: written
    type: records
    title: "`invoices` holds the five invoices"
    topic: invoices
    count: 5
    pass: "`invoices` holds the 5 invoices."
  - id: read
    type: records
    title: The consumer printed every invoice
    topic: invoices
    in_output: true
    pass: "The consumer printed all 5 invoices."
  - id: committed
    type: group
    title: "`billing` committed its offsets at the end of `invoices`"
    group: billing
    topic: invoices
    committed: end
  - id: no-denials
    type: output
    title: No step was refused
    stream: both
    not_regex: "AuthorizationException|AUTHORIZATION_FAILED"
    fail: "A step was still refused: the output shows an authorization error."
    pass: "No authorization error in the output."
---
The billing job worked on the shared test cluster. On the production cluster, which runs
an authorizer, its first run prints a wall of `TopicAuthorizationException` and writes
nothing. The consumer step fails the same way, and the on-call engineer's first guess,
"the topic does not exist", is wrong.

## How Kafka decides

With an **authorizer** on, every request is checked against **ACLs** (access control
lists): rules of the form "principal P may do operation O on resource R". The principal
is the authenticated user, `User:run-<id>` on this lab. Resources are topics, consumer
groups, transactional ids and the cluster itself, named either literally or by
**prefix**. With no matching ACL the answer is no.

What each client needs, as an admin would grant it for this job:

```text
producer: WRITE (+DESCRIBE) on topic run-<id>.invoices
consumer: READ (+DESCRIBE) on topic run-<id>.invoices
          READ on group run-<id>.billing
```

The lab gives every run's user ALL on topics, groups and transactional ids whose names
start with its prefix, with one prefixed ACL per resource type:

```text
kafka-acls.sh --add --allow-principal User:run-<id> --operation All \
  --topic run-<id>. --group run-<id>. --transactional-id run-<id>. \
  --resource-pattern-type prefixed
```

plus DESCRIBE and IDEMPOTENT_WRITE on the cluster.

Creating ACLs needs ALTER on the cluster, which a run's user does not have: trying it
here failed with `ClusterAuthorizationException`. Listing them needs only DESCRIBE:

```sh
kafka-acls.sh --bootstrap-server "$KAFKA_BOOTSTRAP" --command-config client.properties \
  --list --principal "User:$KAFKA_USERNAME"
```

## Reading the errors

Each error names the resource type that was refused:

- `TopicAuthorizationException: Not authorized to access topics: [invoices]`: no ACL
  lets this user use a topic with that name. Kafka answers the same way whether the topic
  exists or not, so the error leaks nothing about other teams' topics.
- `GroupAuthorizationException: Not authorized to access group: billing`: the topic is
  fine now; the consumer group is not covered.
- `ClusterAuthorizationException`: the operation needs a cluster-level right, such as
  creating ACLs or idempotent writes on old brokers.

A consumer meets them one at a time: fix the topic and the group error appears next.

## Common traps

- Reading `TopicAuthorizationException` as "topic missing" and creating the topic. The
  creation is refused too, for the same reason.
- Granting `--operation All` on `--topic '*'` to make it go away. That gives the job
  every topic in the cluster, including other teams'.
- Forgetting the group. A consumer with READ on the topic still fails until its group
  is covered.

## Try it

The starter writes five invoices to `invoices` and reads them back as the group
`billing`. Both steps are refused. List what your user may touch, and make both steps use
names your ACLs cover. `TOPIC_INVOICES` and `GROUP_BILLING` hold the run's names.

### What to look for

The ACL listing shows `operation=ALL` for the prefixed pattern `run-<id>.` on TOPIC,
GROUP and TRANSACTIONAL_ID, and DESCRIBE and IDEMPOTENT_WRITE on CLUSTER. Then the five invoices print, with no authorization error anywhere in
the output, and `billing` ends with its offsets at the end of `invoices`.
