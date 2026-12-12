---
title: The four golden signals
summary: Latency, traffic, errors and saturation, how they map to RED and USE, and why you alert on symptoms rather than causes.
kind: quiz
minutes: 8
concepts: [golden signals, symptoms vs causes, alerting, RED, USE]
assumes: [The RED method, The USE method]
sources:
  - "scenarios/shop/app.py#track"
  - "scenarios/shop/app.py#get_stats"
  - "scenarios/shop/app.py#_observe_pool"
  - "target/opentelemetry-python-contrib/instrumentation/opentelemetry-instrumentation-fastapi/src/opentelemetry/instrumentation/fastapi/__init__.py#FastAPIInstrumentor"
quiz:
  questions:
    - id: mapping
      prompt: "Google's SRE book lists four golden signals: latency, traffic, errors and saturation. Which RED letter has no counterpart among them?"
      options:
        - {id: none, label: "None of them"}
        - {id: rate, label: "Rate"}
        - {id: errors, label: "Errors"}
        - {id: duration, label: "Duration"}
      answer: none
      explanation: "All three RED letters appear in the four golden signals: Traffic = Rate, Errors = Errors, Latency = Duration. The fourth signal, Saturation, is the S of USE—how full your most constrained resource is. Golden signals are RED plus one leading indicator from underneath."
      hint: Match Traffic, Errors, and Latency directly against R, E, and D.
    - id: failed-latency
      prompt: "A dependency is down, so checkout fails fast: errors return in 3 ms instead of the usual 80 ms. What happens to an overall p95 latency panel?"
      options:
        - {id: up, label: "It goes up"}
        - {id: down, label: "It can go down, and the service looks faster while it's broken"}
        - {id: same, label: "Nothing: failed requests aren't counted in latency"}
      answer: down
      explanation: "Fast 3 ms 500s flood the low end of the latency distribution and pull p95 *down*, making an outage look like a performance win on a combined latency graph. HTTP histograms record every request (including 5xx), which is why you must separate successful and failed request latency by status code."
      hint: HTTP duration histograms include failed requests too. What does a flood of 3 ms responses do to p95?
    - id: symptom
      prompt: "Which of these is a **symptom**, in the sense the golden-signals advice uses it? Choose every one."
      multiple: true
      options:
        - {id: errors, label: "2% of checkout requests return 5xx"}
        - {id: cpu, label: "Inventory CPU at 95%"}
        - {id: latency, label: "p95 for `/api/products` is above 500 ms"}
        - {id: pool, label: "The DB pool has 10 of 10 connections in use"}
        - {id: restart, label: "A pod restarted"}
      answer: [errors, latency]
      explanation: "A symptom is direct user pain: failed requests (5xx) or slow responses (high p95). High CPU, a full connection pool, and a pod restart are internal *causes*—they may hurt users, or they may be completely harmless (autoscaling at 95% CPU, a busy pool with zero queue, or a rolling deploy). Page on symptoms; inspect causes to fix them."
      hint: Ask whether an end user directly experiences the problem without looking at your infrastructure dashboards.
    - id: page-on
      prompt: "Which alert should wake someone up at 3 a.m.?"
      options:
        - {id: cpu, label: "CPU above 90% for 5 minutes on any pod"}
        - {id: slo, label: "Checkout is failing fast enough to use up a month's error budget in two days"}
        - {id: restart, label: "Any pod restarted"}
        - {id: log, label: "Any ERROR log line"}
      answer: slo
      explanation: "Only the error-budget burn alert proves both real user impact and urgency. CPU > 90% can be normal autoscaler headroom, pods restart routinely during deploys or node drains, and stray `ERROR` logs happen in healthy systems. Cause-based pages wake engineers for non-incidents and create alert fatigue."
      hint: "A 3 a.m. page requires two things: real user impact *and* urgency that cannot wait until morning."
    - id: saturation-why
      prompt: "If you page on symptoms, why watch saturation at all?"
      options:
        - {id: leading, label: "It is a leading indicator: it tells you a symptom is coming, while there's time to act"}
        - {id: page, label: "It should be paged on too, as a fifth symptom"}
        - {id: none, label: "You shouldn't; it's only for capacity planning"}
      answer: leading
      explanation: "Latency and errors only spike *after* a queue backs up or a resource runs out. Watching saturation (rising pool wait time, shrinking disk headroom, climbing memory) warns you hours or days early—ideal for dashboards and business-hours tickets, and immediately useful when diagnosing why a symptom page fired."
      hint: Does a resource queue start forming before or after users see slow responses?
    - id: traffic-drop
      prompt: "Errors and latency are both perfect, but storefront traffic dropped 70% in the last ten minutes, at 2 p.m. on a weekday. What is the likely state of things?"
      options:
        - {id: good, label: "Healthy: fewer requests, no errors"}
        - {id: bad, label: "Something upstream is broken, such as DNS, the load balancer or the app, and requests are not reaching you"}
        - {id: chaos, label: "The latency chaos was turned off"}
      answer: bad
      explanation: "Requests that never reach your service can't return 5xx or show up as slow. A sharp, non-seasonal traffic drop is often the first signal of a broken DNS record, expired TLS certificate, or misconfigured load balancer upstream of your pods."
      hint: If requests are failing at the load balancer or DNS layer, what do your application's error and latency panels show?
hints:
  - "Map the four golden signals directly to RED + USE: Traffic = Rate, Errors = Errors, Latency = Duration, Saturation = USE's S."
  - "Test every alert candidate with one question: *is a user feeling pain right now, and is it urgent?* If not, it's a cause—put it on a dashboard or ticket, not a page."
---

Teams with 150 alert rules still get blindsided by outages. Engineers get woken at 3 a.m. because one pod hit 92% CPU during a traffic burst nobody noticed—so they start muting Slack channels. Then an expired TLS cert drops 70% of traffic at the load balancer, and not a single error-rate alert fires.

Google's SRE book cuts through that noise with two ideas: the **four golden signals** and the discipline of **paging on symptoms, not causes**.

## How the three frameworks overlap

| Golden signal | What it measures | RED equivalent | USE equivalent |
| --- | --- | --- | --- |
| **Latency** | Time to serve requests (successes and failures separately) | Duration | — |
| **Traffic** | Demand hitting the system (req/s, sessions, messages/s) | Rate | — |
| **Errors** | Rate of explicit (5xx) or implicit (wrong payload, too slow) failures | Errors | Resource errors |
| **Saturation** | How "full" the most constrained resource is | — | Saturation |

They aren't competing frameworks—they are lenses at different layers. RED is the golden signals for microservices; USE zooms into the finite resources underneath.

## Symptoms vs. causes

```text
  SYMPTOMS (user-facing pain)               CAUSES (internal mechanisms)
  ───────────────────────────               ────────────────────────────
  • 5xx error ratio burning SLO             • Pod CPU at 95%
  • p95 latency > 500 ms                    • DB pool 10/10 in use
  • Sudden 70% traffic drop                 • Single pod restart
                                            • Stray ERROR log line
         │                                           │
         ▼                                           ▼
   PAGE ON THESE                             DIAGNOSE WITH THESE
  (few, always matter,                       (dashboards, traces,
   catch unknown causes)                      business-hours tickets)
```

Paging on causes fails in both directions: it wakes you up when users are completely fine (a well-tuned autoscaler *should* run pods hot), and it misses novel failures you never wrote a cause rule for.

> [!WARNING]
> **The fast-failure latency trap:** Suppose normal checkout requests take **80 ms**, and a broken payment dependency causes requests to fail with HTTP 500 in **3 ms**. If your latency panel combines all status codes, a major outage floods the low buckets and pulls p95 *down*—making the service look faster while it is broken. Always split latency by success vs. failure.

> [!TIP]
> **Why keep Traffic as a golden signal?** Because requests that die at DNS, CDN, or the load balancer never reach your service to generate a 5xx. A sudden, unexplained drop in traffic is often your fastest clue that something upstream is down.

## Try it

Work through the 6 scenarios below to test your instincts on golden signals, symptom-based alerting, and failure modes.

**What to look for:** Separate *what a user feels* (symptoms) from *why it happened* (causes), and watch how Saturation acts as an early warning without needing to page at 3 a.m.

