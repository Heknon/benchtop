# Phase 3: Define the subject adapter

**Goal:** decide exactly how learners interact with the target system, what the
checks can observe, and which faults can be injected. This is the bridge
between a generic course platform and this particular subject.

**Read:** `docs/outline.md`, [subject adapter template](../references/adapter-template.md),
[check patterns](../references/check-patterns.md), [platform](../references/platform.md).

**Produce:** `docs/adapter.md`, from [`templates/adapter.md`](../templates/adapter.md).

## Checklist

1. [ ] **Learner outputs.** For each lesson kind in the outline, define what the
   learner submits: code (which language, which entry point), config (which
   file, merged with what base), queries (which language, against what data),
   actions in a UI (which UI, verified through which API), or answers. For
   answer-only kinds (quiz), "none: graded from the answer key" is a valid
   execution path.
2. [ ] **Execution.** For code and config: how is it run, with what
   environment, in what sandbox, with what timeout and limits? It must be the
   way the system really runs it, the same CLI or entry point.
3. [ ] **Observable state.** List every source the checks read, with how to
   read it: captured output, HTTP responses, database rows, files, telemetry
   captured by a tap, metrics or query APIs. For each: latency (how long until
   it's visible) and how to attribute it to one learner run (a run id in a
   header, label, resource attribute, namespace, vhost, schema or temp dir).
4. [ ] **Check types.** From [check patterns](../references/check-patterns.md),
   pick the types the course needs and define any new ones: name, parameters,
   pass condition, and the failure message. This table is the complete list of
   `type:` values lessons may use; `lint_lessons.py --adapter` enforces it.
5. [ ] **Scenario.** The live system that query lessons, experiments and
   incidents run against: which components, what background traffic, how it's
   reset. Prefer the subject's own example app or a small, realistic one.
   Write the reset as a sequence that ends in a verified healthy state (see
   [platform: scenario reset](../references/platform.md#scenario-reset)): every
   service including the load generator, wait for every node, check every
   response, re-create the topology, move placement home.
6. [ ] **Fault catalogue.** For every incident and failure-mode lesson, the fault
   that causes it: name, parameters, how it's injected (API, flag, env var,
   config reload, restart), how it's removed, and the evidence it produces.
   Faults must be **reversible** and **time-boxed**: fill the `Time limit`
   column for every row (lesson faults expire after the course's fault TTL,
   drill faults end with the drill, a load generator has its own duration).
   Use the same fault ids the outline's capstone incidents name, spelled
   identically; add any that are missing. For each fault also check:
   - **It acts on what is already running.** A setting read only when a
     connection or channel opens needs the fault to reopen them too.
     *Why:* RabbitMQ's `consumer_timeout` set at runtime changed nothing until
     the pipeline's channels were reopened; the incident showed no symptom.
   - **It spares the platform.** A fault that closes connections or kills
     processes excludes the course's own observers (tracers, exporters).
     *Why:* `close_connections` also closed the lab's firehose tracer, and
     every later check read nothing.
   - **Its intensity shows the intended mechanism and not a louder one.**
     *Why:* a pool-saturation fault with too much load produced mass 5xx, so
     learners chased errors instead of queueing.
7. [ ] **Isolation.** What stops one learner's run from affecting another's on
   a shared deployment (a vhost and user per run, a schema, a namespace), how
   it is cleaned up (grace period, reaper for idle and orphaned resources), and
   what is deliberately shared (one scenario per course, with faults that
   expire). Every operation that touches infrastructure (stop a node, cut a
   network, start a sandbox) goes through a controller with a Docker driver
   and a Kubernetes driver; list the operations and how each driver does them
   (`server/benchtop/engines/rabbitmq/controller.py`, `controller_k8s.py`).
8. [ ] **Spike it.** Before phase 4, prove the riskiest assumption with a
   throwaway script: run one learner submission, read one observable, inject one
   fault and see its evidence, then reset and see the evidence go. Paste the
   output into the artifact. One fault is enough here; phase 6's incident
   suite proves the rest.

## Exit criteria

- `python <skill>/tools/lint_artifacts.py courses/<course>/docs/adapter.md` passes.
- Every lesson kind in the outline has an output, an execution path and at least one check type.
- Every incident in the outline maps to a fault in the catalogue (checked by
  `lint_artifacts.py` when `outline.md` sits next to `adapter.md`).
- The spike output is in the artifact.

## Common mistakes

- Checks that read the learner's source text instead of what it did.
- Faults that can't be undone without restarting everything.
- No run attribution, so two runs (or two learners) see each other's results.
- A fault catalogue without time limits: one learner's forgotten fault breaks
  the shared scenario for everyone until someone resets it.
- Infrastructure operations written for Docker only, so the course cannot run
  on the OpenShift deployment.
