# Platform: {{subject}}

Replace every `{{...}}` placeholder.

## Decision

{{Engine: existing (otel / rabbitmq), new (server/benchtop/engines/<engine>/), or static; what was reused from Benchtop and what was written, and why.}}

## Start

```bash
{{one command that starts Benchtop with this course and its default components}}
```

Optional components: {{how to enable each one}}

## Content

| Folder | Holds |
|---|---|
| `courses/{{course}}/lessons/<pack>/` | {{lesson packs}} |
| `courses/{{course}}/backends/<id>/` | {{backend plugins}} |
| `courses/{{course}}/scenarios/<id>/` | {{the shared scenario}} |
| `server/benchtop/engines/{{engine}}/` | {{engine, check types, controller}} |

## Lesson kinds

| Kind | Workbench | Graded by |
|---|---|---|
| {{code}} | {{editor + console + inspector}} | {{check types}} |

## Check types

| Type | Reads | Defined in |
|---|---|---|
| {{span}} | {{captured telemetry}} | `{{server/benchtop/engines/<engine>/checks.py}}` |

## Runner isolation

| Control | Setting |
|---|---|
| User | {{any UID; no runAsUser}} |
| Filesystem | {{read-only + scratch}} |
| Limits | {{CPU, memory, PIDs, timeout}} |
| Network | {{what is reachable}} |

## Multi-user and deployment

| Requirement | How this course meets it |
|---|---|
| Per-user isolation | {{the unit each run gets, its cleanup and reaper}} |
| Shared scenario | {{one per course; fault TTL; who can inject}} |
| Controller | {{operations; Docker driver; Kubernetes driver}} |
| Arbitrary UID | {{images and data dirs: group 0, group-writable}} |
| Routes | {{each UI a learner opens, and its public URL setting}} |
| NetworkPolicies | {{what may talk to what}} |
| Auth | {{LDAP / local accounts, tested how}} |
| Recovery | {{what to do when the shared system is left hung (e.g. unclean full stop)}} |

## Smoke lesson

{{lesson id; starter result; solution result; with two users at once}}
