---
title: What chaos engineering is
summary: Experiments with a hypothesis, a steady state and a way to stop, not breaking things at random.
kind: quiz
minutes: 5
concepts: [steady state, hypothesis, blast radius, abort conditions]
assumes: [SLIs]
sources:
  - "scenarios/shop/app.py#set_chaos"
  - "scenarios/shop/app.py#apply_chaos"
  - "scenarios/shop/app.py#chaos_active"
quiz:
  questions:
    - id: steady
      prompt: What is a *steady state* in a chaos experiment?
      options:
        - {id: metric, label: "A user-facing measure, like checkout success rate or p95 latency, within its normal range"}
        - {id: cpu, label: "CPU, memory and connection counts on every host within their normal range"}
        - {id: errors, label: "Zero error logs from every service for the duration of the experiment"}
        - {id: quiet, label: "A period with no deploys, so any change you see comes from the fault"}
      answer: metric
      explanation: "Steady state is defined by a user-facing SLI (such as checkout success rate or p95 latency) within its normal range, so you measure whether users actually felt the fault. Host CPU/memory move for harmless reasons, healthy systems emit occasional `ERROR` logs, and a deploy freeze is a precondition, not a steady-state metric."
      hint: Think back to symptoms vs. causes—what tells you whether customers still experience a working service?
    - id: hypothesis
      prompt: Which is a usable hypothesis?
      options:
        - {id: good, label: "Checkout success stays above 99% while payments has 300 ms of extra latency"}
        - {id: direction, label: "Checkout gets slower when payments gets slower"}
        - {id: survives, label: "The shop survives losing payments"}
        - {id: watch, label: "Add 300 ms to payments and watch the dashboards"}
      answer: good
      explanation: "A usable hypothesis is falsifiable: it names the exact fault (300 ms on payments), the steady-state metric (checkout success), and the pass/fail threshold (>99%). 'Gets slower' is trivially true without telling you if users were harmed, 'survives' has no measurable bar, and 'watch the dashboards' is exploration without a hypothesis."
      hint: "A scientific hypothesis needs three concrete parts so it yields an unambiguous yes or no: fault, metric, and threshold."
    - id: abort
      prompt: Why does every experiment need an abort condition?
      options:
        - {id: harm, label: "So the fault is removed automatically if customers feel it beyond an agreed limit"}
        - {id: confirmed, label: "So the experiment stops as soon as the hypothesis is confirmed, saving time"}
        - {id: oncall, label: "So on-call knows an experiment is running and doesn't page anyone"}
        - {id: data, label: "So the experiment collects enough data before it's allowed to stop"}
      answer: harm
      explanation: "Abort conditions are automated circuit breakers: if user impact crosses a pre-agreed threshold, the harness immediately removes the fault without waiting for human reaction time. Stopping early when things look fine hides slow-building failures (like pool exhaustion), and on-call still needs to be informed beforehand."
      hint: What turns "this experiment is hurting real users" into an immediate, automatic safety net?
    - id: radius
      prompt: You're running your first latency experiment on a payments dependency. What's the right blast radius?
      options:
        - {id: small, label: "One instance or a small share of traffic, for a short time, then widen"}
        - {id: all, label: "All traffic for a short time, so the signal is strong enough to read"}
        - {id: staging, label: "Only staging, until the system has passed in production once"}
        - {id: offpeak, label: "All traffic, but only off-peak, when fewer customers are affected"}
      answer: small
      explanation: "Contain the blast radius to the smallest slice that still gives a valid signal—one pod or a small percentage of traffic for a short duration—and widen only after the hypothesis holds. Hitting 100% of traffic (even off-peak) risks a full outage for everyone online, and staging rarely mirrors production traffic or failure modes."
      hint: How do you test in a realistic environment while ensuring a wrong guess affects the fewest possible users?
    - id: value
      prompt: An experiment's hypothesis is rejected. What was it worth?
      options:
        - {id: "found", label: "A weakness found on your schedule instead of during an outage"}
        - {id: "nothing", label: "Little: the goal is to show the system is resilient, so it has to be rerun"}
        - {id: "rollback", label: "It's a failed change: roll back whatever the experiment touched and move on"}
      answer: "found"
      explanation: "A disproven hypothesis is the highest-value outcome in chaos engineering: you uncovered a real resilience gap at 2 p.m. on a Tuesday with an abort guardrail in place, instead of at 3 a.m. during a peak outage. Fix the underlying weakness, then rerun the experiment to verify the fix."
      hint: Would you rather discover a missing timeout during a controlled 2-minute test or during a real outage?
hints:
  - "Every chaos experiment is anchored on a **user-facing steady state** (an SLI), not internal host metrics."
  - "A valid hypothesis is falsifiable: it states the exact fault, the metric being watched, and the numeric pass/fail boundary."
  - "Safety comes from two controls: starting with a **small blast radius** and wiring up an **automatic abort condition**."
---

Killing random pods in production to "see what happens" is not chaos engineering—it is causing an unscheduled outage. Real **chaos engineering** is the scientific method applied to distributed systems: controlled experiments designed to uncover hidden weaknesses on a Tuesday afternoon with guardrails in place, rather than at 3 a.m. during peak traffic.

## The chaos experiment loop

```text
  1. Steady State  ──> Pick a user-facing SLI (e.g., checkout success > 99%)
          │
  2. Hypothesis    ──> "Steady state holds when [specific fault] occurs"
          │
  3. Blast Radius  ──> Scope small (1 pod or small % of traffic, short window)
          │
  4. Inject Fault  ──> Latency, 5xx errors, packet loss, or instance kill
          │
  5. Observe/Abort ──> Chart SLI live; auto-abort if abort threshold is crossed
          │
  6. Learn & Fix   ──> If rejected: fix the weakness, then re-run to prove it
```

## Breaking things vs. chaos engineering

| Element | Reckless fault injection | Disciplined chaos engineering |
| --- | --- | --- |
| **Steady state** | "CPU looks normal, no error logs" | User-facing SLI (success ratio, p95 latency) |
| **Hypothesis** | "Let's inject latency and watch dashboards" | Falsifiable: *"Search p95 stays < 200 ms with 1 replica down for 2 min"* |
| **Blast radius** | 100% of traffic (even off-peak) | Smallest meaningful slice first, then widen gradually |
| **Safety net** | Manual Ctrl-C when Slack blows up | Automated **abort condition** that removes the fault immediately |

> [!WARNING]
> **The biggest mindset trap:** Treating a rejected hypothesis as a "failed" experiment. Finding out that a missing timeout or retry storm breaks checkout during a 2-minute controlled test is a **win**—you found it on your schedule, with an automatic abort, and you can now fix it and re-test.

> [!NOTE]
> In the hands-on chaos labs that follow, the Signal Shop harness injects real faults, charts your steady-state metric live against your hypothesis, and automatically aborts if the abort line is crossed. Because the shop is shared across learners, only one experiment runs at a time (others can watch it live).

## Try it

Answer the 5 questions below to lock in the four pillars—steady state, falsifiable hypothesis, blast radius, and abort conditions—before running live faults on the shop.

**What to look for:** Notice how every concept connects back to earlier lessons: steady state is just an **SLI**, abort conditions protect your **error budget**, and you only run chaos experiments when you have error budget to spend.

