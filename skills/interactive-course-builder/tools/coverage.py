#!/usr/bin/env python3
"""Check that every concept is taught, or listed as a deliberate gap.

  - priority >= 9 concepts must be taught by at least one lesson
  - blast >= 3 concepts must be taught by a lesson of stage failure or capstone
  - every other concept must be taught or appear in "Deliberate gaps"
  - lessons may only use concept ids that exist in the concept map
  - with --lessons: every outline lesson has a folder, and every folder is in the outline

Usage:
    python tools/coverage.py courses/rabbitmq            # docs/concept-map.md, docs/outline.md, lessons/
    python tools/coverage.py courses                     # every course that has both artifacts
    python tools/coverage.py courses/x/docs/concept-map.md courses/x/docs/outline.md [--lessons courses/x/lessons]
    python tools/coverage.py course/concept-map.md course/outline.md --lessons plugins/lessons   # old single-lab layout
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import Report, column, course_args, front_matter, lesson_files, sections, split_list, tables  # noqa: E402

MUST_TEACH = 9


def rows(text: str, section: str) -> list[dict[str, str]]:
    return [r for t in tables(sections(text).get(section, "")) for r in t]


def check(cmap_path: Path, outline_path: Path, lessons: Path | None, allow_missing: bool, rep: Report, prefix: str = "") -> str:
    cmap = cmap_path.read_text(encoding="utf-8")
    concepts, blast = {}, {}
    for r in rows(cmap, "Concepts"):
        cid = column(r, "id").strip()
        if cid:
            p, b = column(r, "priority"), column(r, "blast")
            concepts[cid] = int(p) if p.strip().isdigit() else 0
            blast[cid] = int(b) if b.strip().isdigit() else 0
    gaps = {column(r, "concept").replace("`", "").strip() for r in rows(cmap, "Deliberate gaps")}

    taught: dict[str, list[str]] = {}
    failure_taught: set[str] = set()
    outline_ids = set()
    for r in rows(outline_path.read_text(encoding="utf-8"), "Lessons"):
        lid = column(r, "id").strip()
        outline_ids.add(lid)
        for c in split_list(column(r, "concepts")):
            taught.setdefault(c, []).append(lid)
            if column(r, "stage").strip().lower() in ("failure", "capstone"):
                failure_taught.add(c)

    if lessons:
        folders = {}
        for f in lesson_files(lessons):
            lid = f"{f.parent.parent.name}/{f.parent.name}"
            folders[lid] = f
            fm, _ = front_matter(f.read_text(encoding="utf-8"))
            for c in (fm or {}).get("concepts") or []:
                taught.setdefault(str(c), []).append(lid)
        for lid in sorted(outline_ids - set(folders)):
            (rep.warn if allow_missing else rep.error)(prefix + lid, "in the outline but has no lesson folder")
        for lid in sorted(set(folders) - outline_ids):
            rep.error(prefix + lid, "lesson folder is not in the outline (update the outline first)")

    for cid, priority in sorted(concepts.items(), key=lambda kv: -kv[1]):
        if cid in taught:
            continue
        if priority >= MUST_TEACH:
            rep.error(prefix + cid, f"priority {priority} but no lesson teaches it" + (" (listing it as a gap is not enough)" if cid in gaps else ""))
        elif cid not in gaps:
            rep.error(prefix + cid, f"priority {priority}: not taught and not in Deliberate gaps")
    for cid in sorted(c for c in concepts if blast[c] >= 3 and c in taught and c not in failure_taught):
        rep.error(prefix + cid, f"blast {blast[cid]} but no failure or capstone lesson teaches it")
    for c in sorted(set(taught) - set(concepts)):
        rep.warn(prefix + c, f"used by {', '.join(sorted(set(taught[c])))} but not in the concept map")
    for g in sorted(gaps & set(taught)):
        rep.warn(prefix + g, "listed as a deliberate gap but a lesson teaches it")

    covered = sum(1 for c in concepts if c in taught)
    return f"{covered}/{len(concepts)} concepts taught, {len(gaps)} deliberate gaps"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("inputs", nargs="+", type=Path,
                    help="concept-map.md and outline.md, or one or more courses (courses/<course>, courses/)")
    ap.add_argument("--lessons", type=Path, help="folder with the lesson folders (also reads their `concepts`)")
    ap.add_argument("--allow-missing", action="store_true",
                    help="outline lessons without a folder are warnings, not errors (a course still being written)")
    args = ap.parse_args()
    rep = Report("coverage")
    courses = course_args(args.inputs)
    if courses is not None:
        summaries = []
        for c in courses:
            cm, ol = c.doc("concept-map.md"), c.doc("outline.md")
            if not (cm.exists() and ol.exists()):
                print(f"{c.id}: skipped (no {c.docs.name}/concept-map.md and outline.md)")
                continue
            lessons = c.lessons if c.lessons.is_dir() else None
            summary = check(cm, ol, lessons, args.allow_missing or lessons is None, rep, f"{c.id}: " if len(courses) > 1 else "")
            summaries.append(f"{c.id}: {summary}")
            print(summaries[-1])
        if not summaries:
            rep.error(" ".join(map(str, args.inputs)), "no course with a concept map and an outline")
        return rep.finish("; ".join(summaries))
    if len(args.inputs) != 2:
        ap.error("give concept-map.md and outline.md, or course directories")
    return rep.finish(check(args.inputs[0], args.inputs[1], args.lessons, args.allow_missing, rep))


if __name__ == "__main__":
    sys.exit(main())
