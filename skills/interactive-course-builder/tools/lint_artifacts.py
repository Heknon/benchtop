#!/usr/bin/env python3
"""Check that phase artifacts exist, have every required section, and are filled in.

Usage:
    python tools/lint_artifacts.py courses/x/docs/concept-map.md [courses/x/docs/outline.md ...]
    python tools/lint_artifacts.py courses/x        # course.yaml, paths.yaml and every artifact in docs/
    python tools/lint_artifacts.py courses          # every course
    python tools/lint_artifacts.py course/          # old single-lab layout: every artifact in the folder

course.yaml: required keys, a known engine and status, an `outline:` for planned courses.
paths.yaml (phase 2): every step names a track, module or lesson of outline.md (or of the
real lesson packs once they exist), each path states audience, outcomes and level, and
the hours are computed from the outline's minutes. Needs PyYAML.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import (PLACEHOLDER, Course, Report, column, course_args, find_courses, have_pyyaml,  # noqa: E402
                     load_yaml, outline_tracks, pack_ids, sections, split_list, tables)

REQUIRED = {
    "environment.md": ["Network", "Target", "Tools", "Python modules", "Container images", "Package sources", "Decisions"],
    "concept-map.md": ["Subject", "Inventory", "Concepts", "Failure modes", "Observable surface", "Deliberate gaps"],
    "outline.md": ["Tracks", "Lessons", "Capstone incidents", "Decisions"],
    "adapter.md": ["Learner outputs", "Execution", "Observable state", "Check types", "Scenario",
                   "Fault catalogue", "Isolation", "Spike"],
    "platform.md": ["Decision", "Start", "Content", "Lesson kinds", "Check types", "Runner isolation",
                    "Multi-user and deployment", "Smoke lesson"],
    "verification-report.md": ["Run", "Summary", "Lessons", "Incidents", "Failures found and fixed", "Not verified"],
    "ui-review.md": ["Coverage", "Rounds", "Final pass"],
}
COURSE_KEYS = ["id", "title", "tagline", "description", "engine", "status", "order", "icon", "color", "topics"]
STATUSES = ("live", "beta", "planned")
PATH_KEYS = ["id", "title", "audience", "summary", "level", "outcomes", "steps"]
LEVELS = ("beginner", "intermediate", "advanced", "mixed")
KINDS = {"code", "config", "collector", "query", "quiz", "task", "experiment", "incident"}
STAGES = ["happy", "options", "failure", "judgment", "capstone"]


def lint(path: Path, rep: Report) -> None:
    name = path.name
    if name in YAML_CHECKS:
        if not path.exists():
            rep.error(str(path), "missing")
        else:
            text = path.read_text(encoding="utf-8")
            for m in PLACEHOLDER.finditer(text):
                rep.error(f"{path}:{text[: m.start()].count(chr(10)) + 1}", f"unfilled placeholder {m.group(0)}")
            if PLACEHOLDER.search(text):
                return
            if not have_pyyaml():
                rep.warn(str(path), "PyYAML not installed: not checked (run `python -m benchtop validate`)")
                return
            try:
                YAML_CHECKS[name](path, rep)
            except Exception as e:  # invalid YAML
                rep.error(str(path), f"cannot be read: {e.__class__.__name__}: {str(e).splitlines()[0]}")
        return
    if name not in REQUIRED:
        rep.error(str(path), f"unknown artifact; expected one of {', '.join(REQUIRED)}")
        return
    if not path.exists():
        rep.error(str(path), "missing")
        return
    text = path.read_text(encoding="utf-8")
    for m in PLACEHOLDER.finditer(text):
        line = text[: m.start()].count("\n") + 1
        rep.error(f"{path}:{line}", f"unfilled placeholder {m.group(0)}")
    secs = sections(text)
    for title in REQUIRED[name]:
        if title not in secs:
            rep.error(str(path), f'missing section "## {title}"')
        elif not secs[title].strip():
            rep.error(str(path), f'section "## {title}" is empty')
    check = CONTENT_CHECKS.get(name)
    if check:
        check(path, secs, rep)


def _rows(section_text: str) -> list[dict[str, str]]:
    return [row for table in tables(section_text) for row in table]


def concept_map(path: Path, secs: dict[str, str], rep: Report) -> None:
    rows = _rows(secs.get("Concepts", ""))
    if not rows:
        rep.error(str(path), "Concepts has no table rows")
        return
    high = 0
    seen = set()
    for row in rows:
        cid = column(row, "id")
        where = f"{path} concept {cid or '?'}"
        if not cid:
            rep.error(where, "row has no id")
        if cid in seen:
            rep.error(where, "duplicate id")
        seen.add(cid)
        try:
            scores = [int(column(row, k)) for k in ("freq", "blast", "confusion")]
            priority = int(column(row, "priority"))
        except ValueError:
            rep.error(where, "scores and priority must be integers")
            continue
        if any(not 1 <= s <= 5 for s in scores):
            rep.error(where, "scores must be 1-5")
        if priority != sum(scores):
            rep.error(where, f"priority {priority} != {sum(scores)} (freq + blast + confusion)")
        if priority >= 12:
            high += 1
        if "`" not in column(row, "artifacts"):
            rep.error(where, "no backticked artifact citation")
        if scores[2] >= 3 and not column(row, "confusion evidence").strip():
            rep.warn(where, "confusion >= 3 but no evidence given")
    if len(rows) < 10:
        rep.warn(str(path), f"only {len(rows)} concepts; a medium system usually has 25-80")
    if high > len(rows) / 4:
        rep.error(str(path), f"{high}/{len(rows)} concepts have priority >= 12; at most a quarter may. Spread the scores.")
    blast = {column(r, "id") for r in rows if column(r, "blast").isdigit() and int(column(r, "blast")) >= 3}
    covered = {column(r, "concept") for r in _rows(secs.get("Failure modes", ""))}
    for cid in sorted(blast - covered):
        rep.error(f"{path} concept {cid}", "blast >= 3 but no row in Failure modes")


def outline(path: Path, secs: dict[str, str], rep: Report) -> None:
    rows = _rows(secs.get("Lessons", ""))
    if not rows:
        rep.error(str(path), "Lessons has no table rows")
    ids = set()
    for row in rows:
        lid = column(row, "id")
        where = f"{path} lesson {lid or '?'}"
        if not re.fullmatch(r"[a-z0-9-]+/[a-z0-9-]+", lid):
            rep.error(where, "id must be track-id/lesson-slug")
        if lid in ids:
            rep.error(where, "duplicate id")
        ids.add(lid)
        kind = column(row, "kind").strip().lower()
        if kind not in KINDS:
            rep.error(where, f"kind '{kind}' not one of {sorted(KINDS)}")
        stage = column(row, "stage").strip().lower()
        if stage not in STAGES:
            rep.error(where, f"stage '{stage}' not one of {STAGES}")
        elif kind == "incident" and stage != "capstone":
            rep.error(where, "incident lessons are stage capstone")
        minutes = column(row, "min")
        if not minutes.isdigit() or not 3 <= int(minutes) <= 15:
            rep.error(where, "minutes must be 3-15")
        for col in ("concepts", "assumes", "checks observe"):
            if not column(row, col).strip():
                rep.error(where, f"empty {col}")
        if "`" not in column(row, "sources"):
            rep.error(where, "no backticked source citation")
    for mod, body in sections(secs.get("Lessons", ""), level=3).items():
        if "**Assumes:**" not in body:
            rep.error(f"{path} {mod}", "module has no **Assumes:** line")
    incidents = _rows(secs.get("Capstone incidents", ""))
    if len(incidents) < 4:
        rep.error(str(path), f"{len(incidents)} capstone incidents; need at least 4")
    by_track: dict[str, set[str]] = {}
    for row in rows:
        by_track.setdefault(column(row, "id").split("/")[0], set()).add(column(row, "stage").strip().lower())
    for track, stages in by_track.items():
        order = [s for s in STAGES if s in stages]
        if "happy" not in stages and stages != {"capstone"}:
            rep.error(f"{path} track {track}", "no happy-path lesson")
        if "failure" not in stages and "capstone" not in stages:
            rep.error(f"{path} track {track}", "no failure-mode or capstone lesson")
    course_root = path.parent.parent
    if (course_root / "course.yaml").exists():
        mine = {column(r, "id").split("/")[0] for r in rows}
        for other in Course(course_root).siblings():
            clash = mine & (set(pack_ids(other.lessons)) | outline_tracks(other.doc("outline.md")))
            for t in sorted(clash):
                rep.error(f"{path} track {t}", f"also a pack of course '{other.id}'; lesson ids are pack/slug, so track ids must be unique site-wide")
    for row in incidents:
        for col in ("symptom", "hidden fault", "fault", "misleading", "signals", "evidence"):
            if not column(row, col).strip():
                rep.error(f"{path} incident {column(row, 'id')}", f"empty {col}")


def adapter(path: Path, secs: dict[str, str], rep: Report) -> None:
    faults = {column(r, "fault").replace("`", "").strip() for r in _rows(secs.get("Fault catalogue", ""))}
    outline_path = path.with_name("outline.md")
    if outline_path.exists():
        osecs = sections(outline_path.read_text(encoding="utf-8"))
        for row in _rows(osecs.get("Capstone incidents", "")):
            used = [f.strip() for f in re.findall(r"`([^`]+)`", column(row, "fault"))] or [column(row, "fault").strip()]
            for f in used:
                if f and f not in faults:
                    rep.error(f"{path} fault catalogue", f"incident {column(row, 'id')} uses fault '{f}', which is not in the catalogue")
    spike = secs.get("Spike", "")
    blocks = re.findall(r"```[^\n]*\n(.*?)```", spike, re.S)
    if len(blocks) < 2 or not all(b.strip() for b in blocks[:2]):
        rep.error(str(path), "Spike needs the command and its pasted output in code blocks")
    for row in _rows(secs.get("Fault catalogue", "")):
        for col in ("removed", "time limit", "evidence"):
            if not column(row, col).strip():
                rep.error(f"{path} fault {column(row, 'fault')}", f"empty {col}: faults must be reversible, time-boxed and observable")
    for row in _rows(secs.get("Observable state", "")):
        if not column(row, "attribution").strip():
            rep.error(f"{path} source {column(row, 'source')}", "no run attribution")


def verification(path: Path, secs: dict[str, str], rep: Report) -> None:
    for row in _rows(secs.get("Summary", "")):
        if re.search(r"\bFAIL\b", column(row, "result")):
            rep.error(f"{path} suite {column(row, 'suite')}", "result is FAIL")
    for row in _rows(secs.get("Lessons", "")) + _rows(secs.get("Incidents", "")):
        cells = " ".join(row.values())
        if re.search(r"\bFAIL\b(?! as expected)|\bFAILS\b(?! as expected)", cells):
            rep.error(f"{path} {column(row, 'lesson', 'incident')}", "unexpected failure")


def ui_review(path: Path, secs: dict[str, str], rep: Report) -> None:
    final = secs.get("Final pass", "")
    unticked = re.findall(r"^\s*- \[ \] (.*)$", final, re.M)
    for item in unticked:
        rep.error(f"{path} final pass", f"not ticked: {item}")
    if not re.search(r"^\s*- \[x\]", final, re.M | re.I):
        rep.error(f"{path} final pass", "no ticked checklist items")
    widths = set(re.findall(r"\b(390|768|1024|1280|1440)\b", secs.get("Coverage", "")))
    if len(widths) < 5:
        rep.error(f"{path} coverage", "must cover widths 390, 768, 1024, 1280 and 1440")


def hours(minutes: float) -> float:
    """Same rounding as benchtop.catalog.hours: up to the next half hour."""
    return max(0.5, -(-minutes // 30) / 2) if minutes else 0.0


def course_yaml(path: Path, rep: Report) -> None:
    meta = load_yaml(path) or {}
    if not isinstance(meta, dict):
        rep.error(str(path), "not a mapping")
        return
    for key in COURSE_KEYS:
        if meta.get(key) in (None, "", []):
            rep.error(str(path), f"no '{key}'")
    if meta.get("id") and str(meta["id"]) != path.parent.name:
        rep.error(str(path), f"id '{meta['id']}' differs from the folder name '{path.parent.name}'")
    status = str(meta.get("status", ""))
    if status and status not in STATUSES:
        rep.error(str(path), f"status '{status}' not one of {STATUSES}")
    engines = path.parent.parent.parent / "server" / "benchtop" / "engines"
    engine = str(meta.get("engine", ""))
    if engine and engine != "static" and engines.is_dir() and not (engines / engine).is_dir():
        rep.error(str(path), f"engine '{engine}' has no server/benchtop/engines/{engine}/ (use static, or add the engine)")
    lessons = path.parent / "lessons"
    if status == "planned":
        outline = meta.get("outline") or []
        if not outline:
            rep.error(str(path), "a planned course needs `outline:` [{id, title, summary}]")
        for item in outline:
            if not isinstance(item, dict) or not all(item.get(k) for k in ("id", "title", "summary")):
                rep.error(str(path), f"outline item {item!r} needs id, title and summary")
    elif status in ("live", "beta") and not any(lessons.glob("*/pack.yaml")):
        rep.error(str(path), f"status {status} but no lesson packs in lessons/")
    if status in ("live", "beta") and engine != "static":
        sc = meta.get("scenario")
        if meta.get("scenarios") and not isinstance(sc, dict):
            rep.warn(str(path), "scenarios listed but no `scenario: {reset_loadgen, default_rps, max_rps}` defaults")


def paths_yaml(path: Path, rep: Report) -> None:
    """Phase 2: paths drawn from the outline (or from the packs once they exist)."""
    data = load_yaml(path) or {}
    paths = data.get("paths") if isinstance(data, dict) else None
    if not isinstance(paths, list) or not paths:
        rep.error(str(path), "no `paths:` list")
        return
    course = Course(path.parent)
    # what the steps may name: the outline's tracks, modules and lessons (minutes from the Min column)
    tracks: dict[str, dict[str, list[str]]] = {}
    minutes: dict[str, int] = {}
    outline = course.doc("outline.md")
    if outline.exists():
        lsec = sections(outline.read_text(encoding="utf-8")).get("Lessons", "")
        for head, body in sections(lsec, level=3).items():
            m = re.search(r"([a-z0-9-]+)/([a-z0-9-]+)", head)
            for r in _rows(body):
                lid = column(r, "id").strip()
                if "/" not in lid:
                    continue
                t, slug = lid.split("/", 1)
                tracks.setdefault(t, {}).setdefault(m.group(2) if m and m.group(1) == t else "", []).append(slug)
                mins = column(r, "min").strip()
                minutes[lid] = int(mins) if mins.isdigit() else 0
    if not tracks and not course.lessons.is_dir():
        rep.error(str(path), f"no {course.docs.name}/outline.md and no lessons/ to check the steps against")
        return
    for pid, pf in pack_ids(course.lessons).items():   # real packs win over the outline
        pk = load_yaml(pf) or {}
        tracks[pid] = {str(m.get("id")): [str(x) for x in m.get("lessons") or []] for m in pk.get("modules") or [] if isinstance(m, dict)}
    all_lessons = {f"{t}/{l}" for t, mods in tracks.items() for ls in mods.values() for l in ls}
    seen, covered = set(), set()
    for p in paths:
        if not isinstance(p, dict):
            rep.error(str(path), "a path is not a mapping")
            continue
        w = f"{path} path {p.get('id', '?')}"
        if p.get("id") in seen:
            rep.error(w, "duplicate id")
        seen.add(p.get("id"))
        for key in PATH_KEYS:
            if not p.get(key):
                rep.error(w, f"no '{key}'")
        if p.get("level") and str(p["level"]) not in LEVELS:
            rep.error(w, f"level '{p['level']}' not one of {LEVELS}")
        if isinstance(p.get("outcomes"), list) and not 2 <= len(p["outcomes"]) <= 7 and p.get("id") != "full":
            rep.warn(w, f"{len(p['outcomes'])} outcomes; state 2-7 things the learner can do afterwards")
        core, mine = 0, set()
        for step in p.get("steps") or []:
            step = {"pack": step} if isinstance(step, str) else step
            t = str(step.get("pack")) if isinstance(step, dict) else ""
            if t not in tracks:
                rep.error(w, f"step {step!r}: unknown track/pack '{t}'")
                continue
            sel = [l for m in step.get("modules") or [] for l in tracks[t].get(str(m), [])]
            for m in step.get("modules") or []:
                if str(m) not in tracks[t]:
                    rep.error(w, f"{t}: unknown module '{m}'")
            for l in step.get("lessons") or []:
                if f"{t}/{l}" not in all_lessons:
                    rep.error(w, f"{t}: unknown lesson '{l}'")
                sel.append(str(l))
            if not step.get("modules") and not step.get("lessons"):
                sel = [l for ls in tracks[t].values() for l in ls]
            sel = [l for l in sel if l not in {str(x) for x in step.get("skip") or []}]
            if not step.get("optional"):
                for l in sel:
                    if f"{t}/{l}" not in mine:
                        core += minutes.get(f"{t}/{l}", 0)
                    mine.add(f"{t}/{l}")
        covered |= mine
        if minutes:
            print(f"{path}: path {p.get('id')}: {len(mine)} core lessons, about {hours(core)} h (outline minutes)")
    missing = sorted(all_lessons - covered)
    if missing:
        rep.warn(str(path), f"{len(missing)} lessons in no path's core steps (e.g. {', '.join(missing[:3])}); add a `full` path")
    if len(paths) < 3:
        rep.warn(str(path), f"{len(paths)} paths; most courses need 3-6 (newcomer, experienced, operator, incident fast track, full)")


YAML_CHECKS = {"course.yaml": course_yaml, "paths.yaml": paths_yaml}

CONTENT_CHECKS = {
    "concept-map.md": concept_map,
    "outline.md": outline,
    "adapter.md": adapter,
    "verification-report.md": verification,
    "ui-review.md": ui_review,
}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="+", type=Path)
    args = ap.parse_args()
    rep = Report("lint_artifacts")
    files: list[Path] = []
    courses = course_args(args.paths)
    if courses is not None:
        for c in courses:
            if not c.legacy:
                files.append(c.root / "course.yaml")
                if c.paths_file.exists() or str(c.meta.get("status")) in ("live", "beta"):
                    files.append(c.paths_file)
            files += [c.docs / n for n in REQUIRED if (c.docs / n).exists()]
    else:
        for p in args.paths:
            if p.is_dir():
                files += [p / n for n in REQUIRED if (p / n).exists()]
            else:
                files.append(p)
    for f in files:
        lint(f, rep)
    return rep.finish(f"{len(files)} artifacts")


if __name__ == "__main__":
    sys.exit(main())
