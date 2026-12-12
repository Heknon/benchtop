---
title: The USE method
summary: Utilization, Saturation and Errors for the resources behind a service, using the Signal Shop's connection pool and memory metrics.
kind: quiz
minutes: 10
concepts: [USE method, utilization, saturation, connection pool, queueing, RED vs USE]
assumes: [MetricsQL basics, The RED method]
sources:
  - "scenarios/shop/app.py:349"
  - "scenarios/shop/app.py:354"
  - "scenarios/shop/app.py:215"
  - "backends/victoriametrics/plugin.yaml"
  - "backends/victoriametrics/collector.yaml"
tools: ["victoriametrics:explore", "victoriametrics:vmui"]
quiz:
  questions:
    - id: which-method
      prompt: "Which of these would you watch with USE rather than RED? Choose every one."
      multiple: true
      options:
        - {id: pool, label: "The inventory service's database connection pool"}
        - {id: api, label: "The storefront's `/api/checkout` endpoint"}
        - {id: disk, label: "The disk VictoriaMetrics writes to"}
        - {id: queue, label: "A message queue between two services"}
        - {id: payments, label: "The payments service as checkout sees it"}
      answer: [pool, disk, queue]
      explanation: "USE applies to **resources**—anything with a finite capacity that work queues for (connection pools, disks, CPUs, message queues). RED applies to **request-driven services**—things callers send requests to (`/api/checkout`, `payments`). Mixing them up leads to meaningless metrics like 'utilization of an HTTP endpoint'."
      hint: Ask which items have a finite capacity that work waits for, versus services that answer incoming requests.
    - id: utilization
      prompt: "The inventory service exports `db_client_connection_count` with `db_client_connection_state` = `used` or `idle`. Which query is the pool's utilization?"
      options:
        - {id: ratio, label: "sum(db_client_connection_count{db_client_connection_state=\"used\"}) / sum(db_client_connection_count)"}
        - {id: used, label: "sum(db_client_connection_count{db_client_connection_state=\"used\"})"}
        - {id: rate, label: "rate(db_client_connection_count[5m])"}
        - {id: pending, label: "sum(db_client_connection_pending_requests)"}
      answer: ratio
      explanation: "Utilization is the busy fraction of total capacity: `used / (used + idle)`, a number between 0 and 1. Raw `used` count is meaningless without knowing pool size; `rate()` is invalid because `db_client_connection_count` is an `UpDownCounter` (it goes up and down, not monotonically); `pending_requests` measures saturation, not utilization."
      hint: Utilization is a dimensionless ratio between 0 and 1 (`busy / total capacity`), and remember this metric is an `UpDownCounter`, not a monotonic counter.
    - id: saturation
      prompt: "Which of these measure the pool's **saturation**? Choose every one."
      multiple: true
      options:
        - {id: pending, label: "`db_client_connection_pending_requests`: requests waiting for a connection"}
        - {id: wait, label: "`db_client_connection_wait_time_seconds`: time spent waiting for a connection"}
        - {id: used, label: "Connections in state `used`"}
        - {id: errors, label: "5xx responses from inventory"}
      answer: [pending, wait]
      explanation: "Saturation measures extra work the resource cannot serve right now—either how many requests are queued (`pending_requests`) or how long they wait (`wait_time_seconds`). `used` connections belong to utilization, and HTTP 5xx responses are a service-level RED error symptom, not pool saturation."
      hint: Saturation tracks work that is *waiting* for the resource, not work currently executing or HTTP responses.
    - id: bursts
      prompt: "A dashboard shows the pool at 40% average utilization, yet `db_client_connection_pending_requests` regularly goes above zero. What's the likely explanation?"
      options:
        - {id: bug, label: "The metric is wrong: you can't queue below 100%"}
        - {id: burst, label: "Load is bursty: for short moments every connection is busy, and the average hides it"}
        - {id: errors, label: "Connections are failing and being retried"}
      answer: burst
      explanation: "Utilization averaged over a 15-second scrape interval or 5-minute window hides sub-second bursts. If 20 requests arrive in the same 50 ms, they exhaust the pool and queue even if the pool sits idle the rest of the second. Saturation surfaces the micro-bursts that average utilization conceals."
      hint: Think about what a 15-second scrape or 5-minute average does to a 50 ms traffic spike.
    - id: active-requests
      prompt: "`http_server_active_requests` counts requests in flight. The shop's services are async Python with no fixed worker limit. Which USE letter is it closest to?"
      options:
        - {id: u, label: "Utilization"}
        - {id: s, label: "Saturation"}
        - {id: e, label: "Errors"}
      answer: s
      explanation: "Utilization requires a denominator (total capacity), which an unbounded async loop lacks. By Little's Law (`in-flight = arrival_rate × latency`), if `http_server_active_requests` climbs while arrival rate is flat, requests are backing up waiting on something—making it a practical saturation proxy."
      hint: Utilization requires a fixed capacity to divide by. What does a growing pile of in-flight work indicate when request rate is flat?
    - id: memory
      prompt: "`process_memory_usage_bytes` for one inventory instance climbs steadily for an hour. Rate, errors and latency all look normal. What should you conclude?"
      options:
        - {id: fine, label: "Nothing: RED is healthy, so users are fine"}
        - {id: leading, label: "A resource is running out. RED will look fine until it doesn't, so act before the process is killed"}
        - {id: scale, label: "Add more instances: traffic must be growing"}
      answer: leading
      explanation: "A steady memory climb with flat traffic is a classic leak—a leading indicator. RED stays green right up until the container hits its cgroup limit and gets OOM-killed, dropping every in-flight request. USE catches exhaustion *before* it becomes a user-facing RED incident. Scaling out just gives you more leaking pods."
      hint: RED shows pain *right now*. What happens when a container's memory reaches its limit?
    - id: missing
      prompt: "Which USE signal for the shop's services can you **not** find in VictoriaMetrics? Search the metric names in Explore or VMUI."
      options:
        - {id: cpu, label: "CPU utilization"}
        - {id: memory, label: "Memory usage"}
        - {id: pool, label: "Connection pool usage"}
        - {id: pending, label: "Connection pool queue"}
      answer: cpu
      explanation: "The shop's Python services export process memory (`process_memory_usage_bytes`) and inventory's DB pool metrics (`db_client_connection_*`), but no CPU metric. In production, CPU and disk USE metrics usually come from infrastructure collectors (`hostmetrics`, `kubeletstats`, or cAdvisor) rather than application code."
      hint: "Open Grafana Explore or VMUI and search the metric browser for prefixes `process_`, `db_client_`, and `cpu`."
hints:
  - "Utilization = `busy / capacity` (a 0–1 fraction). Saturation = queued work or wait time. Errors = resource-level failures (timeouts, dropped packets), not HTTP 5xx."
  - "Remember that `UpDownCounter` gauges (like active connections) go up and down, so never wrap them in `rate()`."
  - "Use Grafana Explore or VMUI to check which `process_*` and `db_client_*` metrics exist in VictoriaMetrics."
---

RED tells you *that* users are hurting—p95 latency just jumped from 80 ms to 2 s. It does not tell you *why*. When a request-driven service slows down or starts failing, the root cause is almost always a finite resource running out of headroom: a database connection pool, CPU cores, disk I/O, or memory.

Brendan Gregg's **USE method** gives you a systematic checklist for every **resource** underneath a service:

| Letter | Question | Example: worker thread pool |
| --- | --- | --- |
| **Utilization** | What fraction of capacity is busy? | `busy_threads / total_threads` (0 to 1) |
| **Saturation** | How much extra work is waiting (and for how long)? | Queued jobs; p95 queue wait time |
| **Errors** | Is the resource itself failing? | Pool acquire timeouts, rejected tasks |

## How RED and USE fit together

```text
  [ Callers / Users ]
          │
          ▼   RED (outside-in: Rate, Errors, Duration)   ──> Page on symptoms here
  ┌───────────────┐
  │  API Service  │
  └───────┬───────┘
          │
          ▼   USE (inside-out: Utilization, Saturation, Errors) ──> Diagnose & predict here
  [ DB Pool ]  [ CPU ]  [ Memory ]  [ Disk ]  [ Queue ]
```

Alert on **RED** because users feel service symptoms directly. Use **USE** to diagnose what broke during an incident—and as a leading indicator to spot leaks or growing queues *before* they become user-visible outages.

## Parallel example: measuring a worker pool

Suppose a background service exports a fixed-size worker pool gauge (`worker_pool_slots{state="busy"|"idle"}`) and a queue-wait histogram (`worker_pool_wait_seconds_bucket`):

```metricsql
# Utilization: busy fraction of total capacity (no rate() on a gauge!)
sum(worker_pool_slots{state="busy"}) / sum(worker_pool_slots)

# Saturation: p95 time jobs wait before getting a worker
histogram_quantile(0.95, sum by (le) (rate(worker_pool_wait_seconds_bucket[5m])))
```

> [!WARNING]
> **Two common USE traps:**
> 1. **Trusting average utilization alone.** A pool at 40% average utilization over a minute can still hit 100% during 50 ms traffic bursts, causing requests to queue. Always pair utilization with **saturation**.
> 2. **Calling `rate()` on a gauge or `UpDownCounter`.** Connection counts and memory bytes go up and down; `rate()` is only for monotonically increasing counters.

> [!NOTE]
> Even without a fixed capacity denominator, Little's Law (`in-flight = arrival_rate × latency`) means a rising count of in-flight requests at constant traffic is a strong **saturation** proxy.

## Try it

In the Signal Shop, the `inventory` service exports its database connection pool (`db_client_connection_count`, `db_client_connection_pending_requests`, `db_client_connection_wait_time_seconds`) and every service exports `process_memory_usage_bytes`.

**What to look for:** Open **Grafana Explore** or **VMUI** alongside the 7 questions below to verify which USE metrics are actually present in VictoriaMetrics—and notice which classic infrastructure metric is missing from application-level telemetry.

