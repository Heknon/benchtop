"""Grade quiz, experiment and incident answers. Answer keys never leave the server.

Question kinds:

* options (single or `multiple`)     `answer: b` or `answer: [a, c]`
* text                               `answer` plus `accept: [...]`; case, quotes and number formats don't matter
* time        (incidents)            the real fault start, within `tolerance_s`
* outcome     (experiments)          held / rejected / aborted, from the run itself
* live                               the value a command prints in the learner's workspace right now
* evidence    (incidents)            a read-only command run in the investigation console; its output
                                     must show the fault (`expect_regex`), and the command must
                                     match `must_match` if given
"""

from __future__ import annotations

import re
import time
from typing import Any, Awaitable, Callable

_NUMBER_WORDS = {w: n for n, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())}


def _clean(text: Any) -> str:
    return " ".join(str(text).strip().strip("`'\"").replace("`", "").lower().split())


def _first_number(text: str) -> float | None:
    t = _clean(text)
    m = re.search(r"-?(\d+(?:\.\d*)?|\.\d+)\s*(%?)", t)
    if m:
        v = float(m.group(1))
        return v / 100 if m.group(2) else v
    for word in re.findall(r"[a-z]+", t):
        if word in _NUMBER_WORDS:
            return float(_NUMBER_WORDS[word])
    return None


def free_text_matches(given: object, expected: object) -> bool:
    if isinstance(given, list):
        given = " ".join(map(str, given))
    if _clean(given) == _clean(expected):
        return True
    try:
        want = float(str(expected).strip().rstrip("%"))
    except ValueError:
        return False
    got = _first_number(str(given))
    if got is None:
        return False
    return any(abs(g - want) <= 1e-9 * max(1.0, abs(want)) for g in (got, got * 100))


def _scalar(answer: str | list[str]) -> str:
    return str(answer if isinstance(answer, str) else (answer[0] if answer else ""))


async def grade(
    lesson,
    question_id: str,
    answer: str | list[str],
    *,
    activity=None,
    live: Callable[[dict], Awaitable[tuple[bool, str]]] | None = None,
    evidence: Callable[[dict, str], Awaitable[tuple[bool, str]]] | None = None,
) -> dict:
    questions = (lesson.meta.get("quiz") or {}).get("questions") or []
    for i, q in enumerate(questions):
        if str(q.get("id", f"q{i}")) != question_id:
            continue
        kind = q.get("kind")
        if kind == "time":
            if not activity or activity.fault_started is None:
                return {"correct": False, "explanation": "Start the incident and let it run until something breaks."}
            try:
                picked = float(_scalar(answer)) / 1000
            except ValueError:
                return {"correct": False, "explanation": "Enter a time."}
            off = picked - activity.fault_started
            tol = float(q.get("tolerance_s", 45))
            if abs(off) <= tol:
                return {"correct": True, "explanation": q.get("explanation", f"The change landed at {time.strftime('%H:%M:%S', time.localtime(activity.fault_started))}.")}
            return {"correct": False, "explanation": f"Too {'late' if off > 0 else 'early'}. " + q.get("hint", "Look for the first commit or apply that touched it.")}
        if kind == "outcome":
            if not activity or activity.status == "running":
                return {"correct": False, "explanation": "Run the experiment to the end first."}
            if activity.status == "stopped":
                return {"correct": False, "explanation": "The run was stopped early. Run it again to the end."}
            actual = "aborted" if activity.status == "aborted" else "held" if activity.hypothesis_held else "rejected"
            ok = _scalar(answer) == actual
            return {"correct": ok, "explanation": q.get("explanation", "") if ok else q.get("hint", "Compare the availability line with the limit during the change.")}
        if kind == "live":
            if live is None:
                return {"correct": False, "explanation": "This question reads your workspace; set the lesson up first."}
            ok_read, value = await live(q)
            if not ok_read:
                return {"correct": False, "explanation": value}
            ok = free_text_matches(answer, value)
            return {"correct": ok, "explanation": q.get("explanation", f"It is {value}.") if ok else q.get("hint", "Not what the workspace shows. Look again.")}
        if kind == "evidence":
            if evidence is None:
                return {"correct": False, "explanation": "The investigation console isn't available."}
            command = _scalar(answer).strip()
            if not command:
                return {"correct": False, "explanation": "Enter the command you would show a colleague."}
            if q.get("must_match") and not re.search(q["must_match"], command):
                return {"correct": False, "explanation": q.get("hint_command", "That command doesn't look at the right thing.")}
            ok, out = await evidence(q, command)
            return {"correct": ok, "explanation": q.get("explanation", "That output shows it.") if ok else out}
        expected = q.get("answer")
        if isinstance(expected, list):
            got = answer if isinstance(answer, list) else [answer]
            correct = sorted(map(str, expected)) == sorted(map(str, got))
        else:
            accepted = [expected] + list(q.get("accept") or [])
            correct = any(free_text_matches(answer, a) for a in accepted)
        return {"correct": correct, "explanation": q.get("explanation", "") if correct else q.get("hint", "Not quite. Look again.")}
    raise KeyError(question_id)
