#!/usr/bin/env python3
"""Check every lesson folder: front matter, required files, checks, assumes, sources, prose,
quiz giveaways; and, given a course, its packs and paths.yaml.

Usage:
    python tools/lint_lessons.py courses/rabbitmq          # one Benchtop course (adapter: docs/adapter.md if present)
    python tools/lint_lessons.py courses                   # every course (also: pack ids unique across courses)
    python tools/lint_lessons.py courses/rabbitmq/lessons --adapter courses/rabbitmq/docs/adapter.md
    python tools/lint_lessons.py plugins/lessons --adapter course/adapter.md   # old single-lab layout
    python tools/lint_lessons.py courses/x --skip sources   # e.g. for a course about a public technology

In course mode it also checks: every pack has a unique id across all courses; every
lesson is listed in its pack; code-running kinds are ones the course's engine runs
(read from server/benchtop/engines/<engine>/__init__.py `code_kinds`, else `run_kinds`); paths.yaml
references real packs, modules and lessons (needs PyYAML; `python -m benchtop validate`
is the authority) and prints each path's hours.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import (PLACEHOLDER, Course, Report, column, course_args, front_matter, have_pyyaml,  # noqa: E402
                     lesson_files, load_yaml, pack_ids, sections, tables)

NEEDS_FILES = {"code", "config", "collector", "query"}      # starter.* and solution.*
NEEDS_CHECKS = {"code", "config", "collector", "query", "task"}
NEEDS_QUESTIONS = {"quiz", "incident", "experiment"}
NEEDS_HINTS = NEEDS_CHECKS | {"incident"}
KINDS = NEEDS_FILES | NEEDS_CHECKS | NEEDS_QUESTIONS
SLOP = [
    r"\bin this lesson,? (we|you) will\b", r"\bwelcome to\b", r"\blet's dive\b", r"\bdive (deep|into)\b",
    r"\bsupercharge\b", r"\bunlock\b", r"\bseamless(ly)?\b", r"\bjourney\b", r"\bgame[- ]changer\b",
    r"\bin today's\b",
]
GENERIC = [r"\bfoo\b", r"\bacme\b", r"\bjohn doe\b", r"\bexample\.com\b", r"\bmy[-_]service\b"]
EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿⭐✅]")
DIAGRAM_WIDTH = 62   # wider ASCII diagrams overflow the lesson pane on a phone or a narrow split
GIVEAWAY_HINT = re.compile(r"^\W*(answer|solution)\s*:", re.I)


def lint_lesson(path: Path, root: Path, skip: set[str], rep: Report, packed: set[str], types: set[str]) -> None:
    folder = path.parent
    where = str(folder.relative_to(root))
    text = path.read_text(encoding="utf-8")
    fm, body = front_matter(text)
    if fm is None:
        rep.error(where, "lesson.md has no valid front matter")
        return
    # {{...}} inside code is legitimate (e.g. a Grafana legend template); outside it is an unfilled template
    for m in PLACEHOLDER.finditer(re.sub(r"```.*?```|`[^`]*`", "", text, flags=re.S)):
        rep.error(where, f"unfilled placeholder {m.group(0)}")

    required = ["title", "summary", "kind", "minutes", "concepts", "assumes", "sources"]
    for key in required:
        if key in skip:
            continue
        if key not in fm:
            rep.error(where, f"front matter has no '{key}'")
        elif key not in ("assumes",) and fm[key] in (None, "", []):
            rep.error(where, f"'{key}' is empty")

    kind = str(fm.get("kind", "code"))
    if kind not in KINDS:
        rep.error(where, f"kind '{kind}' not one of {sorted(KINDS)}")
    title = str(fm.get("title", ""))
    if re.search(r"\b[A-Z][a-z]+ [A-Z][a-z]+ [A-Z][a-z]+", title) and title.istitle():
        rep.warn(where, f"title looks like Title Case: '{title}' (use sentence case)")
    minutes = fm.get("minutes")
    if isinstance(minutes, int) and not 2 <= minutes <= 20:
        rep.warn(where, f"minutes {minutes} is outside 2-20")

    if kind in NEEDS_CHECKS and "checks" not in skip:
        checks = fm.get("checks") or []
        if not checks:
            rep.error(where, f"a {kind} lesson needs checks")
        for c in checks if isinstance(checks, list) else []:
            if isinstance(c, dict) and "_raw" not in c and not c.get("title"):
                rep.error(where, f"check {c.get('id', '?')} has no title")
    if kind in NEEDS_QUESTIONS:
        quiz = fm.get("quiz")
        has_questions = isinstance(quiz, dict) and (quiz.get("questions") or "_raw" in quiz)
        if not has_questions:
            where_q = " (found top-level `questions:`; move it under `quiz:`)" if "questions" in fm else ""
            rep.error(where, f"a {kind} lesson needs `quiz: {{questions: [...]}}`{where_q}")
        if kind in ("incident", "experiment") and not fm.get(kind):
            rep.error(where, f"an {kind} lesson needs an `{kind}:` block")
    if types:
        fm_raw = text.split("\n---", 1)[0]
        checks_raw = fm_raw.split("\nchecks:", 1)[1] if "\nchecks:" in fm_raw else ""
        checks_raw = re.split(r"\n[A-Za-z_]", checks_raw, maxsplit=1)[0]
        for t in re.findall(r"^\s*(?:-\s+)?type:\s*[\"']?([\w.-]+)", checks_raw, re.M):
            if t not in types:
                rep.error(where, f"check type '{t}' is not defined in adapter.md Check types ({', '.join(sorted(types))})")
    quiz = fm.get("quiz") if isinstance(fm.get("quiz"), dict) else {}
    for q in quiz.get("questions") or []:
        if not isinstance(q, dict):
            continue
        for o in q.get("options") or []:
            if isinstance(o, dict) and isinstance(o.get("id"), bool):
                rep.error(where, f"question {q.get('id')}: option id {o['id']!r} is a YAML boolean (write yes/no/on/off in quotes)")
        if isinstance(q.get("answer"), bool):
            rep.error(where, f"question {q.get('id')}: answer {q['answer']!r} is a YAML boolean (quote it)")
    lint_questions(fm, kind, where, rep)
    for h in fm.get("hints") or []:
        if isinstance(h, str) and GIVEAWAY_HINT.search(h):
            rep.warn(where, f"hint gives the answer away ('{h[:40]}...'); lead to where to look instead")
    if kind in NEEDS_HINTS and "hints" not in skip and not fm.get("hints"):
        rep.error(where, "no hints")

    if kind in NEEDS_FILES:
        starters = sorted(folder.glob("starter.*"))
        solutions = sorted(folder.glob("solution.*"))
        if not starters:
            rep.error(where, "no starter.* file")
        if not solutions:
            rep.error(where, "no solution.* file")
        if starters and solutions:
            s, sol = starters[0].read_text(encoding="utf-8"), solutions[0].read_text(encoding="utf-8")
            if s.strip() == sol.strip():
                rep.error(where, "starter is identical to solution")
            if kind in {"code", "config", "collector"} and "TODO" not in s:
                rep.warn(where, "starter has no TODO marking where to work")
            if starters[0].suffix == ".py":
                try:
                    compile(s, str(starters[0]), "exec")
                except SyntaxError as e:
                    rep.error(where, f"starter does not parse: {e.msg} (line {e.lineno})")
                try:
                    compile(sol, str(solutions[0]), "exec")
                except SyntaxError as e:
                    rep.error(where, f"solution does not parse: {e.msg} (line {e.lineno})")

    prose = re.sub(r"```.*?```", "", body, flags=re.S)
    if len(prose.split()) < 40:
        rep.warn(where, f"prose is very short ({len(prose.split())} words)")
    for pattern in SLOP:
        m = re.search(pattern, prose, re.I)
        if m:
            rep.error(where, f"slop phrase: '{m.group(0)}'")
    for pattern in GENERIC:
        m = re.search(pattern, text, re.I)
        if m:
            rep.warn(where, f"generic example name '{m.group(0)}'; use names from the target system")
    if EMOJI.search(text):
        rep.error(where, "emoji in lesson")
    for block in re.findall(r"```(?:text)?\n(.*?)```", body, re.S):
        if re.search(r"[─│┌┐└┘├┤┬┴┼▶◀►◄]|-->|<--|\+--", block):
            wide = max((len(line) for line in block.splitlines()), default=0)
            if wide > DIAGRAM_WIDTH:
                rep.warn(where, f"diagram {wide} characters wide; keep diagrams within {DIAGRAM_WIDTH}")
    callouts = len(re.findall(r"^> \[!(NOTE|TIP|WARNING|IMPORTANT|CAUTION)\]", body, re.M))
    if callouts > 1:
        rep.warn(where, f"{callouts} callouts; use at most one")
    if packed and folder.name not in packed:
        rep.warn(where, "not listed in any pack.yaml module")


def _label(o: dict) -> str:
    return re.sub(r"[`*_]", "", str(o.get("label", ""))).strip()


def lint_questions(fm: dict, kind: str, where: str, rep: Report) -> None:
    """Giveaways and ungradeable questions (each rule comes from a real audit finding)."""
    quiz = fm.get("quiz") if isinstance(fm.get("quiz"), dict) else {}
    questions = [q for q in quiz.get("questions") or [] if isinstance(q, dict)]
    block = fm.get(kind) if isinstance(fm.get(kind), dict) else {}
    if kind == "incident" and any(q.get("kind") == "time" for q in questions):
        fault_steps = [s for s in block.get("timeline") or [] if isinstance(s, dict) and s.get("fault")]
        if fault_steps and not any(isinstance(s.get("at"), dict) for s in fault_steps):
            rep.warn(where, "a time question with a fixed fault offset: draw the start per run (`at: {min, max}`), "
                            "or pressing Start is always within tolerance")
    for q in questions:
        qid = q.get("id", "?")
        opts = [o for o in q.get("options") or [] if isinstance(o, dict)]
        answer = q.get("answer")
        answers = {str(a) for a in (answer if isinstance(answer, list) else [answer])} if answer is not None else set()
        if opts and answers:
            right = [o for o in opts if str(o.get("id")) in answers]
            wrong = [o for o in opts if str(o.get("id")) not in answers]
            if not right and not any(k in o for o in opts for k in ("min", "max")):
                rep.error(where, f"question {qid}: answer {sorted(answers)} is not an option id")
            if right and wrong and len(right) == 1:
                rl, wl = len(_label(right[0])), max(len(_label(o)) for o in wrong)
                if rl > 40 and rl > 1.8 * wl:
                    rep.warn(where, f"question {qid}: the right option is much longer than the others ({rl} vs {wl} chars); "
                                    "the longest, most careful option reads as the answer")
            prompt = re.sub(r"[`*_]", "", str(q.get("prompt", ""))).lower()
            for o in right:
                lab = _label(o).lower()
                if len(lab) >= 4 and len(right) < len(opts) and re.search(rf"\b{re.escape(lab)}\b", prompt):
                    if not any(re.search(rf"\b{re.escape(_label(w).lower())}\b", prompt) for w in wrong if len(_label(w)) >= 4):
                        rep.warn(where, f"question {qid}: the prompt names the answer ('{_label(o)}') and no distractor")
        bands = [o for o in opts if "min" in o or "max" in o]
        if len(bands) >= 2:
            spans = sorted((float(o.get("min", float("-inf"))), float(o.get("max", float("inf"))), str(o.get("id"))) for o in bands)
            for (lo1, hi1, a), (lo2, hi2, b) in zip(spans, spans[1:]):
                if lo2 > hi1:
                    rep.warn(where, f"question {qid}: bands '{a}' and '{b}' leave a gap ({hi1} to {lo2}); a measured value can match no option")
                elif lo2 < hi1:
                    rep.warn(where, f"question {qid}: bands '{a}' and '{b}' overlap ({lo2} to {hi1})")
        exp = q.get("expect") if isinstance(q.get("expect"), dict) else {}
        val = exp.get("value") if isinstance(exp.get("value"), dict) else None
        if kind == "incident" and q.get("kind") == "query" and val is not None:
            two_sided = {"lt", "lte"} & set(val) and {"gt", "gte"} & set(val)
            if not two_sided and not (q.get("must_match") or q.get("mistakes")):
                rep.warn(where, f"question {qid}: evidence value bounded on one side only and no must_match/mistakes; "
                                "a wrong method (raw counter, sum of everything) can pass")


def packed_lessons(root: Path) -> set[str]:
    names: set[str] = set()
    for pack in root.rglob("pack.yaml"):
        for m in re.finditer(r"lessons:\s*\[([^\]]*)\]", pack.read_text(encoding="utf-8")):
            names.update(x.strip() for x in m.group(1).split(",") if x.strip())
        for block in re.finditer(r"lessons:\s*\n((?:\s+-\s*\S+\n?)+)", pack.read_text(encoding="utf-8")):
            names.update(re.findall(r"-\s*(\S+)", block.group(1)))
    return names


ENGINE_RUN_KINDS = re.compile(r"run_kinds\s*=\s*\(([^)]*)\)")
ENGINE_CODE_KINDS = re.compile(r"^\s*code_kinds\s*=\s*\(([^)]*)\)", re.M)


def engine_run_kinds(course: Course, engine: str) -> set[str] | None:
    """The kinds an engine runs code for, read from the Benchtop server next to `courses/`."""
    root = course.courses_root
    if root is None:
        return None
    if engine == "static":
        return set()
    init = root.parent / "server" / "benchtop" / "engines" / engine / "__init__.py"
    if not init.exists():
        return None
    text = init.read_text(encoding="utf-8")
    # code_kinds (kinds run by any route, e.g. an engine's own jobs) wins over run_kinds.
    m = ENGINE_CODE_KINDS.search(text) or ENGINE_RUN_KINDS.search(text)
    return set(re.findall(r"[\"']([\w-]+)[\"']", m.group(1))) if m else set()


def hours(minutes: float) -> float:
    """Same rounding as benchtop.catalog.hours: up to the next half hour."""
    import math

    return max(0.5, math.ceil(minutes / 30) / 2) if minutes else 0.0


def lint_paths(course: Course, lessons: dict[str, dict], packs: dict[str, dict], rep: Report) -> list[str]:
    """paths.yaml against the real packs and lessons. Returns one summary line per path."""
    where = str(course.paths_file)
    status = str(course.meta.get("status", "live"))
    if not course.paths_file.exists():
        if status in ("live", "beta") and lessons:
            rep.error(where, "missing: every course ships recommended paths (see templates/paths.yaml)")
        return []
    if not have_pyyaml():
        rep.warn(where, "PyYAML not installed: paths not checked; run `python -m benchtop validate`")
        return []
    data = load_yaml(course.paths_file) or {}
    paths = data.get("paths") if isinstance(data, dict) else None
    if not isinstance(paths, list) or not paths:
        rep.error(where, "no `paths:` list")
        return []
    out, in_any = [], set()
    ids = set()
    for p in paths:
        if not isinstance(p, dict):
            rep.error(where, "a path is not a mapping")
            continue
        pid = str(p.get("id", "?"))
        w = f"{where} path {pid}"
        if pid in ids:
            rep.error(w, "duplicate id")
        ids.add(pid)
        for key in ("id", "title", "audience", "summary", "level", "outcomes", "steps"):
            if not p.get(key):
                rep.error(w, f"no '{key}'")
        core = optional = 0.0
        chosen: list[str] = []
        for step in p.get("steps") or []:
            step = {"pack": step} if isinstance(step, str) else step
            if not isinstance(step, dict) or str(step.get("pack")) not in packs:
                rep.error(w, f"step {step!r}: unknown pack")
                continue
            pk = packs[str(step["pack"])]
            mods = {str(m.get("id")): [str(x) for x in m.get("lessons") or []] for m in pk.get("modules") or [] if isinstance(m, dict)}
            sel: list[str] = []
            for m in step.get("modules") or []:
                if str(m) not in mods:
                    rep.error(w, f"pack {step['pack']}: unknown module '{m}'")
                sel += mods.get(str(m), [])
            for l in step.get("lessons") or []:
                if f"{step['pack']}/{l}" not in lessons:
                    rep.error(w, f"pack {step['pack']}: unknown lesson '{l}'")
                sel.append(str(l))
            if not step.get("modules") and not step.get("lessons"):
                sel = [l for ls in mods.values() for l in ls]
            for l in step.get("skip") or []:
                if str(l) not in sel:
                    rep.error(w, f"pack {step['pack']}: skips '{l}', which the step does not include")
            sel = [l for l in sel if l not in {str(x) for x in step.get("skip") or []}]
            for l in sel:
                lid = f"{step['pack']}/{l}"
                if lid in chosen or lid not in lessons:
                    continue
                chosen.append(lid)
                mins = float(lessons[lid].get("minutes") or 0)
                if step.get("optional"):
                    optional += mins
                else:
                    core += mins
                    in_any.add(lid)
        out.append(f"path {pid}: {len(chosen)} lessons, {hours(core)} h core" + (f" + {hours(optional)} h optional" if optional else ""))
    missing = sorted(set(lessons) - in_any)
    if missing:
        rep.warn(where, f"{len(missing)} lessons are in no path's core steps (e.g. {', '.join(missing[:3])}); add a `full` path")
    if len(paths) < 3:
        rep.warn(where, f"{len(paths)} paths; most courses need 3-6 (newcomer, experienced, operator, incident fast track, full)")
    return out


def lint_course(course: Course, args: argparse.Namespace, rep: Report, all_packs: dict[str, list[str]]) -> int:
    """A Benchtop course: its lessons, packs, engine kinds and paths. Returns the lesson count."""
    if not course.lessons.is_dir():
        if str(course.meta.get("status")) != "planned":
            rep.error(str(course.root), "no lessons/ folder (only `status: planned` courses may have none)")
        return 0
    types: set[str] = set()
    adapter = args.adapter or (course.doc("adapter.md") if course.doc("adapter.md").exists() else None)
    if adapter:
        body = sections(adapter.read_text(encoding="utf-8")).get("Check types", "")
        types = {column(r, "type").replace("`", "").strip() for t in tables(body) for r in t} - {""}
    files = lesson_files(course.lessons)
    packed = packed_lessons(course.lessons)
    for f in files:
        lint_lesson(f, course.lessons, set(args.skip), rep, packed, types)
    packs: dict[str, dict] = {}
    for pid, pf in pack_ids(course.lessons).items():
        all_packs.setdefault(pid, []).append(course.id)
        if pf.parent.name != pid:
            rep.warn(str(pf), f"pack id '{pid}' differs from its folder name '{pf.parent.name}'")
        packs[pid] = (load_yaml(pf) or {}) if have_pyyaml() else {}
    for d in sorted(p for p in course.lessons.iterdir() if p.is_dir() and not (p / "pack.yaml").exists()):
        rep.error(str(d), "lesson folder group with no pack.yaml")
    lessons: dict[str, dict] = {}
    run_kinds = engine_run_kinds(course, str(course.meta.get("engine", "")))
    for f in files:
        fm, _ = front_matter(f.read_text(encoding="utf-8"))
        pack_dir = f.parent.parent
        pid = next((k for k, v in pack_ids(course.lessons).items() if v.parent == pack_dir), pack_dir.name)
        lessons[f"{pid}/{f.parent.name}"] = fm or {}
        kind = str((fm or {}).get("kind", "code"))
        if run_kinds is not None and kind in NEEDS_FILES - {"query"} and kind not in run_kinds:
            rep.error(f"{course.id}/{pid}/{f.parent.name}", f"kind '{kind}' runs code, but engine "
                      f"'{course.meta.get('engine')}' runs only {sorted(run_kinds) or 'nothing'}: add an engine or change the kind")
    for line in lint_paths(course, lessons, packs, rep):
        print(f"{course.id}: {line}")
    return len(files)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root", type=Path, nargs="+",
                    help="a lessons folder, a course (courses/<course>), a courses/ folder or a Benchtop checkout")
    ap.add_argument("--skip", action="append", default=[], help="front-matter key not to require (repeatable)")
    ap.add_argument("--adapter", type=Path, help="adapter.md: check types must be listed in its Check types table")
    args = ap.parse_args()
    rep = Report("lint_lessons")
    courses = course_args(args.root)
    if courses and not all(c.legacy for c in courses):
        all_packs: dict[str, list[str]] = {}
        n = sum(lint_course(c, args, rep, all_packs) for c in courses)
        # pack ids are lesson-id prefixes, so they must be unique across every course on the site
        for c in {s.root: s for c in courses for s in c.siblings()}.values():
            if c.root not in {x.root for x in courses}:
                for pid in pack_ids(c.lessons):
                    all_packs.setdefault(pid, []).append(c.id)
        for pid, owners in sorted(all_packs.items()):
            if len(owners) > 1:
                rep.error(f"pack {pid}", f"id used by several courses ({', '.join(owners)}); lesson ids are pack/slug, so pack ids must be unique site-wide")
        return rep.finish(f"{len(courses)} courses, {n} lessons")
    roots = [c.lessons for c in courses] if courses else args.root
    types: set[str] = set()
    if args.adapter:
        body = sections(args.adapter.read_text(encoding="utf-8")).get("Check types", "")
        types = {column(r, "type").replace("`", "").strip() for t in tables(body) for r in t} - {""}
        if not types:
            rep.error(str(args.adapter), "no Check types table rows")
    n = 0
    for root in roots:
        files = lesson_files(root)
        if not files:
            rep.error(str(root), "no lesson.md files found")
        packed = packed_lessons(root)
        for f in files:
            lint_lesson(f, root, set(args.skip), rep, packed, types)
        n += len(files)
    return rep.finish(f"{n} lessons")


if __name__ == "__main__":
    sys.exit(main())
