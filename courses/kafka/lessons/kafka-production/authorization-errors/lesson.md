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
The billing job ran cleanly on the shared staging cluster. On its first deploy to
production — where Kafka's authorizer is enabled — the producer prints a wall of
`TopicAuthorizationException` and writes nothing. The consumer fails the same way. The
on-call engineer's first instinct ("someone forgot to create the `invoices` topic") is
wrong: the topic exists, but the job is asking for a name its user is not allowed to
touch.

## How Kafka authorizes every request

Authentication (SASL or mTLS) tells the broker *who* you are. **Authorization** decides
*what* that identity is allowed to do. When an authorizer is active, every request is
checked against **ACLs** (access control lists) before it touches any data:

```text
Request: User:run-<id>  --[WRITE]-->  Topic: invoices
   |
   v
Authorizer checks ACLs:
  1. Any matching DENY rule?  --> Reject
  2. Any matching ALLOW rule? --> Allow
  3. No matching rule?        --> Reject (default deny)
```

Each ACL rule specifies four things:

- **Principal** — the authenticated user, such as `User:run-<id>`.
- **Resource type and name** — a `TOPIC`, `GROUP`, `TRANSACTIONAL_ID`, or `CLUSTER`.
- **Pattern type** — `LITERAL` (exact name) or `PREFIXED` (any name starting with that
  prefix).
- **Operation** — what the principal may do (`READ`, `WRITE`, `DESCRIBE`, `CREATE`,
  `ALTER`, `ALL`, and so on).

On a shared cluster, operators rarely grant access to `*` (every topic). Instead, each
team or workload gets a **prefixed namespace** so it can create and use its own topics
and groups without reading or corrupting another team's data. In a minimal least-privilege
setup, this billing job would need:

```text
producer: WRITE (+DESCRIBE) on topic run-<id>.invoices
consumer: READ  (+DESCRIBE) on topic run-<id>.invoices
          READ              on group run-<id>.billing
```

In this lab, every run's user is granted `ALL` on topics, groups, and transactional IDs
that start with its prefix (`run-<id>.`), using prefixed ACLs equivalent to:

```text
kafka-acls.sh --add --allow-principal User:run-<id> --operation All \
  --topic run-<id>. --group run-<id>. --transactional-id run-<id>. \
  --resource-pattern-type prefixed
```

plus `DESCRIBE` and `IDEMPOTENT_WRITE` on the cluster resource.

## Inspecting your own permissions

Creating or modifying ACLs requires `ALTER` on the cluster, which normal application users
do not have (trying `--add` here fails with `ClusterAuthorizationException`). Listing
existing ACLs only requires `DESCRIBE`:

```sh
kafka-acls.sh --bootstrap-server "$KAFKA_BOOTSTRAP" \
  --command-config client.properties \
  --list --principal "User:$KAFKA_USERNAME"
```

When a job fails with an authorization error, listing its principal's ACLs immediately
shows the exact resource prefixes it is allowed to use, so you can compare them against
the topic and group names in the job's command line or config.

## Reading the three authorization errors

Each exception names the **resource type** that failed the check, not just that a check
failed:

- **`TopicAuthorizationException: Not authorized to access topics: [invoices]`** — no
  `ALLOW` rule covers this principal for that topic name. Kafka intentionally returns the
  same error whether the topic exists or not, so an unauthorized client cannot probe the
  cluster to discover other teams' topic names.
- **`GroupAuthorizationException: Not authorized to access group: billing`** — the topic
  check passed, but the consumer's `group.id` is outside any `GROUP` ACL granted to this
  user.
- **`ClusterAuthorizationException`** — the request needs a cluster-level permission such
  as `ALTER` (modifying ACLs or configs) or `IDEMPOTENT_WRITE` on older brokers.

> [!TIP]
> A consumer hits authorization checks in stages: it checks the **topic** first (to fetch
> metadata and subscribe) and the **consumer group** next (to join the group and commit
> offsets). Fixing the topic name often reveals a `GroupAuthorizationException` on the
> very next run.

## Common traps

- **Treating `TopicAuthorizationException` as "topic does not exist" and trying to create
  it.** Creation checks the same topic ACLs and fails with the same exception; check the
  topic name against the user's ACL prefix first.
- **Granting `--operation All` on `--topic '*'` to unblock a deploy.** That hands the
  service full read, write, and delete access to every team's topics on the cluster.
- **Updating the topic name but forgetting `--group`.** A consumer with `READ` on the
  topic still cannot join a group or commit offsets until its group name also matches a
  `GROUP` ACL.

## Try it

The starter script tries to produce five invoices to `invoices` and consume them back
under the group `billing`. Both names sit outside your user's prefixed ACLs, so both steps
are refused.

First, add a `kafka-acls.sh --list` call for `User:$KAFKA_USERNAME` so the script prints
what your user is allowed to touch. Then update both the producer and the consumer to use
the names your ACLs cover — the lab exports them as `$TOPIC_INVOICES` and
`$GROUP_BILLING`.

### What to look for

The output starts with the ACL listing showing `operation=ALL` on the prefixed pattern
`run-<id>.` for `TOPIC`, `GROUP`, and `TRANSACTIONAL_ID` (plus `DESCRIBE` and
`IDEMPOTENT_WRITE` on `CLUSTER`). After that, all five invoices print cleanly with zero
authorization errors on stdout or stderr, and the `billing` group finishes with its offsets
committed at the end of `invoices`.
