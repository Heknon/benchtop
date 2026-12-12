---
title: Tail sampling
summary: Keep every error and every slow trace, and only a sample of the boring ones.
kind: collector
filename: collector.yaml
minutes: 10
concepts: [tail_sampling, decision_wait, policies]
assumes: [Sampling, Collector pipelines]
sources:
  - "deploy/collector/base.yaml"
  - "target/opentelemetry-collector-contrib/processor/tailsamplingprocessor/config.go#Config"
runtime: {service: checkout, timeout: 30}
collector: {settle_s: 5}
checks:
- id: errors
  type: span
  title: All 10 failed checkouts are kept
  where: {name: checkout, parent: root, status: error}
  count: {min: 10}
- id: slow
  type: span
  title: All 10 slow checkouts (over 500 ms) are kept
  where: {name: checkout, parent: root, min_duration_ms: 500}
  count: {min: 10}
- id: sampled
  type: span
  title: A sample of the 80 fast, successful ones is kept too (21 to 40 traces in total)
  where: {name: checkout, parent: root}
  count: {min: 21, max: 40}
- id: whole
  type: span
  title: Kept traces are whole, with their `charge-card` child
  where: {name: charge-card, parent: checkout}
  count: {min: 21, max: 40}
hints:
- 'Define a `tail_sampling` processor with `decision_wait: 2s` and a `policies:` list, and wire it into `service.pipelines.traces.processors` before `batch`.'
- 'Policies are OR-ed: add three policies—one `type: status_code` for errors, one `type: latency` for slow traces, and one `type: probabilistic` for a baseline sample.'
- 'Configure `status_code: {status_codes: [ERROR]}`, `latency: {threshold_ms: 500}`, and `probabilistic: {sampling_percentage: 10}`.'
---

Head sampling at the SDK decides whether to keep a trace the moment the root span *starts*—before anyone knows whether the request will throw an exception or stall for two seconds. Sample 10% at the head and you silently throw away 90% of your outages.

**Tail sampling** flips that around: it decides *after* the trace completes, so you can keep 100% of errors and slow requests while storing only a thin slice of fast, healthy traffic.

## Buffering and policy evaluation

Because spans belonging to one trace arrive over time and from different services, the `tail_sampling` processor holds spans in memory grouped by `trace_id` for `decision_wait`, then evaluates your **policies** against the whole trace:

```text
incoming spans ──▶ [ buffer by trace_id for decision_wait ] ──▶ evaluate policies (OR)
                                                                   ├── match ──▶ keep WHOLE trace
                                                                   └── none  ──▶ drop WHOLE trace
```

Policies are **OR-ed**: if *any* policy matches, every span in that trace is kept intact. Here is a parallel example that keeps HTTP 5xx traces (by attribute), traces slower than 1 second, and a 5% baseline of everything else:

```yaml
processors:
  tail_sampling:
    decision_wait: 5s
    policies:
      - name: http-5xx
        type: numeric_attribute
        numeric_attribute: {key: http.response.status_code, min_value: 500, max_value: 599}
      - name: very-slow
        type: latency
        latency: {threshold_ms: 1000}
      - name: baseline
        type: probabilistic
        probabilistic: {sampling_percentage: 5}
```

Common policy types:

| Policy `type` | Keeps a trace when… |
|---|---|
| `status_code` | Any span has a listed status (`status_codes: [ERROR]`) |
| `latency` | End-to-end trace duration exceeds `threshold_ms` |
| `probabilistic` | Deterministic hash of `trace_id` falls within `sampling_percentage` |
| `string_attribute` / `numeric_attribute` | Any span carries a matching attribute value |
| `and` / `composite` | Combines multiple sub-policies or enforces a rate limit |

Always include a small `probabilistic` baseline policy alongside error/latency rules—otherwise you lose sight of what normal, healthy traces look like.

## Common traps

> [!WARNING]
> **Trace-ID routing in multi-replica clusters:** Every span of a trace must hit the *same* Collector instance, or each replica decides on a half-trace. When scaling beyond one Collector, deploy a two-tier setup with a `loadbalancing` exporter (`routing_key: traceID`) in front of your tail-sampling tier.

> [!TIP]
> **Tuning `decision_wait`:** Set it too short and child spans arrive after the decision, producing broken traces. Set it too long and memory grows—or in this short lab, the run finishes before the buffer flushes. `decision_wait: 2s` fits this lab's settle window.

## Try it

`traffic.py` sends 100 `checkout` traces (each with a `charge-card` child span): 10 fail with `ERROR`, 10 are slow (650–1500 ms), and 80 are fast and healthy.

Configure a `tail_sampling` processor (`decision_wait: 2s`) to keep 100% of error traces, 100% of traces over 500 ms, and ~10% of the rest, then add it to the `traces` pipeline before `batch`.

**What to look for:** in the **Traces** tab, you should see roughly 25–30 traces instead of 100—all 10 failed checkouts, all 10 slow checkouts, and a handful of fast green ones. Open any trace to confirm both `checkout` and its `charge-card` child survived together.

