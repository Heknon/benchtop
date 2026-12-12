---
title: "{{Sentence-case title naming the idea}}"
summary: "{{One sentence: what the learner will be able to do.}}"
kind: code
minutes: 8
concepts: ["{{concept-id}}"]
assumes: ["{{Lesson title or plain-words skill}}"]
sources:
  - "{{src/real/file.py#Symbol}}"
hints:
  - "{{Where to look.}}"
  - "{{What to compare or which API to use.}}"
  - "{{Nearly there, without the answer itself.}}"
checks:
  - id: "{{short-id}}"
    type: "{{a type from docs/adapter.md Check types}}"
    title: "{{Goal phrased as a fact, e.g. `checkout` carries `app.user.id`}}"
    where: {name: "{{entity}}"}
    success: "{{What the solution measured, with its real numbers.}}"
---

{{The problem as the learner meets it: what they see without this idea, in the target system.}}

```text
{{optional diagram, at most 62 columns wide}}
```

## {{The idea, named}}

{{The mechanism, then a minimal snippet copied or adapted from the cited source. Real names, measured numbers. Explain every term used.}}

```python
# {{snippet}}
```

## Common traps

- {{A mistake the checks name, and why it is wrong.}}

## Try it

1. {{Exactly what to change in the starter.}}
2. Run it.

### What to look for

{{What a correct result looks like (shape, rough size), without the answer.}}
