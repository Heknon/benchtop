---
title: Feature flags
summary: An upgraded cluster runs new code but keeps old behaviour until you enable its feature flags. Find the disabled ones and enable them.
kind: task
minutes: 10
sources:
- "cmd:rabbitmqctl list_feature_flags"
- "cmd:rabbitmqctl enable_feature_flag all"
- "target/plugins/rabbit-3.13.7/ebin/rabbit_core_ff.beam"
concepts: [feature-flags, upgrade-path]
assumes: [Joining and leaving a cluster]
workspace:
  type: sandbox
  sandbox:
    nodes: 3
    cluster: true
    advanced: |
      [{rabbit, [{forced_feature_flags_on_init, []}]}].
console:
  nodes: [sbx1, sbx2, sbx3]
  examples:
  - rabbitmqctl list_feature_flags
  - rabbitmqctl list_feature_flags name state stability
  - rabbitmqctl enable_feature_flag all
checks:
- id: looked
  type: console
  title: You listed the flags before enabling any
  regex: "list_feature_flags"
  before: enable_feature_flag
  hint: "`rabbitmqctl list_feature_flags name state stability` shows each flag and whether it's enabled."
- id: all-enabled
  type: node
  title: Every stable feature flag is enabled on every node
  where: {feature_flags_disabled: [khepri_db]}
  hint: >-
    `rabbitmqctl enable_feature_flag all` enables every stable flag
    cluster-wide. `khepri_db` stays disabled: it's experimental in 3.13 and
    `all` skips it on purpose.
hints:
- "`rabbitmqctl list_feature_flags name state stability`: `stable` flags that show `disabled` are the ones this cluster still owes."
- "A flag is enabled cluster-wide in one step, from any node, and only when every node supports it."
- "`rabbitmqctl enable_feature_flag all`. Then list again: only `khepri_db` (experimental) should be left disabled."
---

During a rolling upgrade, a cluster temporarily runs **mixed versions** —
for example, two nodes on 3.13 talking to one node still on 3.12. If the
3.13 nodes immediately switched to new internal protocols or metadata
formats, the 3.12 node would crash or leave the cluster.

RabbitMQ solves this by decoupling **deploying new code** from **activating
new cluster behaviour**. Every incompatible change sits behind a **feature
flag** that ships **disabled** until an operator explicitly turns it on:

```text
  3.12 cluster ──► Upgrade nodes ──► All 3.13 (flags off)
                   one by one         │
                                      ▼ enable_feature_flag
                                     Full 3.13 (one-way!)
```

Inspect a cluster's flags with `rabbitmqctl list_feature_flags`:

```text
$ rabbitmqctl list_feature_flags name state stability
name                           state     stability
classic_mirrored_queue_version enabled   required
message_containers             disabled  stable
stream_filtering               disabled  stable
khepri_db                      disabled  experimental
```

| `stability` | What it means |
|---|---|
| `required` | Always enabled; nodes refuse to start if a required flag is off. |
| `stable` | Production-ready. Safe to enable once *every* node supports it. |
| `experimental` | Preview features (like `khepri_db` in 3.13). Skipped by `enable_feature_flag all`. |

### Two rules every operator must remember

1. **Future upgrades enforce them.** A node will refuse to boot into a
   higher minor/major version if older flags were never enabled. RabbitMQ
   3.13 requires all 3.12-era flags; 4.x requires all 3.13-era flags.
   Forgetting to enable flags after an upgrade is one of the most common
   reasons the *next* upgrade fails.
2. **Enabling a flag is a one-way ratchet.** You can enable a flag
   cluster-wide from any single node (`rabbitmqctl enable_feature_flag all`),
   and it only succeeds when every cluster member supports it. Once enabled,
   it **cannot be disabled**, and you can no longer roll a node back to the
   previous version. Always upgrade every node and verify cluster health
   *before* enabling flags.

## Try it

This 3-node 3.13 sandbox cluster was upgraded from 3.12 some time ago, and
nobody enabled the new feature flags afterwards.

1. Run `rabbitmqctl list_feature_flags name state stability` **first** to
   see which `stable` flags are still disabled.
2. Enable every stable feature flag across the cluster with
   `rabbitmqctl enable_feature_flag all`.
3. List the flags again to confirm that every `stable` flag is now `enabled`
   and only `khepri_db` (`experimental`) remains `disabled`.

