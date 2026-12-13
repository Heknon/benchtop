"""The catalog: every course Benchtop serves, and each course's recommended paths.

Layout::

    courses/
      <course>/
        course.yaml          title, engine, status, defaults
        paths.yaml           recommended paths through the course (optional)
        lessons/<pack>/      lesson packs (pack.yaml + one folder per lesson)
        backends/<id>/       backend plugins (plugin.yaml, adapter.py)
        scenarios/<id>/      the shared system lessons break (plugin.yaml, app.py)

A course with ``status: planned`` appears in the catalog with its outline but
has no lessons yet.

``paths.yaml`` is declarative::

    paths:
      - id: app-dev-new
        title: App developer, new to RabbitMQ
        audience: You write services that will publish and consume.
        summary: ...
        level: beginner            # beginner | intermediate | advanced
        outcomes: [...]
        steps:
          - pack: amqp                         # a whole pack, in order
          - pack: reliability
            modules: [failures]                # only these modules
          - pack: operations
            lessons: [heartbeats]              # only these lessons (slugs)
            optional: true                     # counted apart from the core hours
          - pack: scale
            skip: [perf-test]                  # the pack minus these lessons

Every reference is checked when the course loads: an unknown pack, module or
lesson is an error, the path is left out, and ``python -m benchtop validate``
fails. A path's hours are computed from its lessons' ``minutes``, so they stay
true when lessons change.
"""

from __future__ import annotations

import logging
import math
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .plugins import Lesson, LessonPack, Registry
from .reloading import load_yaml

log = logging.getLogger("benchtop.catalog")

ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
LEVELS = ("beginner", "intermediate", "advanced", "mixed")
STATUSES = ("live", "beta", "planned")
STEP_KEYS = {"pack", "modules", "lessons", "skip", "optional", "note"}
PATH_KEYS = {"id", "title", "audience", "summary", "level", "outcomes", "steps", "icon", "featured", "prerequisites"}


def hours(minutes: float) -> float:
    """Minutes as hours, rounded up to the next half hour (a path is never 0 h)."""
    return max(0.5, math.ceil(minutes / 30) / 2) if minutes else 0.0


class PathError(ValueError):
    pass


@dataclass
class PathStep:
    pack: str
    lessons: list[str]  # resolved lesson ids, in course order
    optional: bool = False
    note: str = ""
    modules: list[str] = field(default_factory=list)

    def public(self, registry: Registry) -> dict:
        minutes = sum(registry.lesson(l).meta.get("minutes", 5) for l in self.lessons)  # type: ignore[union-attr]
        pack = registry.packs[self.pack]
        return {
            "pack": self.pack,
            "pack_title": pack.manifest.get("title", self.pack),
            "modules": self.modules,
            "lessons": self.lessons,
            "optional": self.optional,
            "note": self.note,
            "minutes": minutes,
            "hours": hours(minutes),
        }


@dataclass
class LearningPath:
    id: str
    title: str
    audience: str
    summary: str
    level: str
    outcomes: list[str]
    steps: list[PathStep]
    icon: str | None = None
    featured: bool = False
    prerequisites: list[str] = field(default_factory=list)

    @property
    def lessons(self) -> list[str]:
        """Every lesson on the path, core and optional, in order, without repeats."""
        seen: dict[str, None] = {}
        for s in self.steps:
            for l in s.lessons:
                seen.setdefault(l, None)
        return list(seen)

    @property
    def required(self) -> list[str]:
        optional = {l for s in self.steps if s.optional for l in s.lessons}
        core = {l for s in self.steps if not s.optional for l in s.lessons}
        return [l for l in self.lessons if l in core or l not in optional]

    def public(self, registry: Registry) -> dict:
        def minutes(ids: list[str]) -> int:
            return sum(registry.lesson(l).meta.get("minutes", 5) for l in ids)  # type: ignore[union-attr]

        required = self.required
        optional = [l for l in self.lessons if l not in set(required)]
        core_min, opt_min = minutes(required), minutes(optional)
        return {
            "id": self.id,
            "title": self.title,
            "audience": self.audience,
            "summary": self.summary,
            "level": self.level,
            "outcomes": self.outcomes,
            "prerequisites": self.prerequisites,
            "icon": self.icon,
            "featured": self.featured,
            "lessons": self.lessons,
            "required": required,
            "optional": optional,
            "minutes": core_min,
            "optional_minutes": opt_min,
            "hours": hours(core_min),
            "optional_hours": hours(opt_min),
            "steps": [s.public(registry) for s in self.steps],
        }

    def summary_public(self, registry: Registry) -> dict:
        full = self.public(registry)
        return {k: full[k] for k in ("id", "title", "audience", "summary", "level", "icon", "featured", "hours", "optional_hours", "minutes")} | {"lessons": len(full["required"]), "optional_lessons": len(full["optional"])}


def _strs(value: Any, where: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(v, (str, int)) and not isinstance(v, bool) for v in value):
        raise PathError(f"{where} must be a list of names")
    return [str(v) for v in value]


def parse_paths(doc: Any, registry: Registry, course_id: str) -> tuple[list[LearningPath], list[str]]:
    """Parse a ``paths.yaml`` document against a course's packs.

    Returns the valid paths and an error per invalid one (or for the file)."""
    if doc is None:
        return [], []
    if not isinstance(doc, dict) or not isinstance(doc.get("paths"), list):
        return [], [f"{course_id}/paths.yaml: expected a top-level `paths:` list"]
    paths: list[LearningPath] = []
    errors: list[str] = []
    seen: set[str] = set()
    for i, raw in enumerate(doc["paths"]):
        label = f"{course_id}/paths.yaml: path #{i + 1}"
        try:
            if not isinstance(raw, dict):
                raise PathError("each path is a mapping")
            pid = str(raw.get("id", ""))
            label = f"{course_id}/paths.yaml: path {pid or '#' + str(i + 1)!s}"
            if not ID.match(pid):
                raise PathError("needs an `id` of lowercase letters, digits and dashes")
            if pid in seen:
                raise PathError("the id is used twice")
            unknown = set(raw) - PATH_KEYS
            if unknown:
                raise PathError(f"unknown key(s): {', '.join(sorted(unknown))}")
            if not raw.get("title"):
                raise PathError("needs a `title`")
            level = str(raw.get("level", "mixed"))
            if level not in LEVELS:
                raise PathError(f"`level` must be one of {', '.join(LEVELS)}")
            steps_raw = raw.get("steps")
            if not isinstance(steps_raw, list) or not steps_raw:
                raise PathError("needs at least one step")
            steps = [_parse_step(s, registry, n) for n, s in enumerate(steps_raw, start=1)]
            path = LearningPath(
                id=pid,
                title=str(raw["title"]),
                audience=str(raw.get("audience", "")),
                summary=str(raw.get("summary", "")).strip(),
                level=level,
                outcomes=_strs(raw.get("outcomes"), "`outcomes`"),
                steps=steps,
                icon=raw.get("icon"),
                featured=bool(raw.get("featured", False)),
                prerequisites=_strs(raw.get("prerequisites"), "`prerequisites`"),
            )
            if not path.lessons:
                raise PathError("its steps select no lessons")
            seen.add(pid)
            paths.append(path)
        except PathError as e:
            errors.append(f"{label}: {e}")
    return paths, errors


def _parse_step(raw: Any, registry: Registry, n: int) -> PathStep:
    where = f"step {n}"
    if isinstance(raw, str):  # shorthand: "- amqp"
        raw = {"pack": raw}
    if not isinstance(raw, dict):
        raise PathError(f"{where}: a step is a pack name or a mapping with `pack:`")
    unknown = set(raw) - STEP_KEYS
    if unknown:
        raise PathError(f"{where}: unknown key(s): {', '.join(sorted(unknown))}")
    pack_id = str(raw.get("pack", ""))
    pack: LessonPack | None = registry.packs.get(pack_id)
    if pack is None:
        known = ", ".join(sorted(registry.packs)) or "none"
        raise PathError(f"{where}: no pack {pack_id!r} in this course (packs: {known})")
    order = [f"{pack_id}/{slug}" for mod in pack.modules for slug in mod.get("lessons", []) if f"{pack_id}/{slug}" in pack.lessons]
    modules = _strs(raw.get("modules"), f"{where}: `modules`")
    lessons = _strs(raw.get("lessons"), f"{where}: `lessons`")
    skip = _strs(raw.get("skip"), f"{where}: `skip`")
    module_ids = {m["id"]: m for m in pack.modules}
    for m in modules:
        if m not in module_ids:
            raise PathError(f"{where}: pack {pack_id!r} has no module {m!r} (modules: {', '.join(module_ids)})")
    for slug in lessons + skip:
        if f"{pack_id}/{slug}" not in pack.lessons:
            raise PathError(f"{where}: pack {pack_id!r} has no lesson {slug!r}")
    selected = order
    if modules or lessons:  # the listed modules plus the listed lessons, in the pack's own order
        wanted = {f"{pack_id}/{slug}" for m in modules for slug in module_ids[m].get("lessons", [])}
        wanted |= {f"{pack_id}/{slug}" for slug in lessons}
        selected = [l for l in order if l in wanted]
    if skip:
        dropped = {f"{pack_id}/{slug}" for slug in skip}
        selected = [l for l in selected if l not in dropped]
    if not selected:
        raise PathError(f"{where}: selects no lessons from {pack_id!r}")
    return PathStep(pack=pack_id, lessons=selected, optional=bool(raw.get("optional", False)), note=str(raw.get("note", "")), modules=modules)


# ---------------------------------------------------------------- courses


@dataclass
class Course:
    id: str
    path: Path
    manifest: dict
    registry: Registry
    paths: list[LearningPath] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def title(self) -> str:
        return self.manifest.get("title", self.id)

    @property
    def status(self) -> str:
        return self.manifest.get("status", "live")

    @property
    def engine(self) -> str:
        return self.manifest.get("engine", "static")

    @property
    def live(self) -> bool:
        return self.status != "planned"

    def path_by_id(self, path_id: str) -> LearningPath | None:
        return next((p for p in self.paths if p.id == path_id), None)

    def lessons(self) -> list[Lesson]:
        return [l for p in self.registry.packs.values() for l in p.lessons.values()]

    def minutes(self) -> int:
        return sum(l.meta.get("minutes", 5) for l in self.lessons())

    def summary(self) -> dict:
        m = self.manifest
        mins = self.minutes()
        return {
            "id": self.id,
            "title": self.title,
            "tagline": m.get("tagline", ""),
            "description": str(m.get("description", "")).strip(),
            "status": self.status,
            "engine": self.engine,
            "order": m.get("order", 100),
            "icon": m.get("icon"),
            "color": m.get("color"),
            "topics": m.get("topics", []),
            "level": m.get("level"),
            "packs": len(self.registry.packs),
            "pack_ids": list(self.registry.packs),
            "lessons": len(self.lessons()),
            "minutes": mins,
            "hours": hours(mins),
            "paths": [p.summary_public(self.registry) for p in self.paths],
            "outline": m.get("outline", []) if not self.live else [],
            "errors": self.errors,
        }

    def detail(self) -> dict:
        return self.summary() | {
            "packs_outline": self.registry.course(),
            "paths": [p.public(self.registry) for p in self.paths],
            "about": m if isinstance(m := self.manifest.get("about"), str) else "",
            "links": self.manifest.get("links", []),
        }


def _course_list(manifest: dict, key: str, env_name: str) -> list[str]:
    """Enabled backends / scenarios: an env override, else the course's default."""
    raw = os.getenv(env_name)
    if raw is not None:
        return [x.strip() for x in raw.split(",") if x.strip()]
    return list((manifest.get(key) or {}).get("enabled", []) if isinstance(manifest.get(key), dict) else manifest.get(key, []) or [])


def load_course(path: Path) -> Course:
    manifest = load_yaml((path / "course.yaml").read_text()) or {}
    cid = manifest.get("id", path.name)
    if not ID.match(cid):
        raise ValueError(f"course id {cid!r} must be lowercase letters, digits and dashes")
    if manifest.get("status", "live") not in STATUSES:
        raise ValueError(f"course {cid}: status must be one of {', '.join(STATUSES)}")
    env_key = cid.upper().replace("-", "_")
    registry = Registry.load(
        path,
        _course_list(manifest, "backends", f"BENCHTOP_{env_key}_BACKENDS"),
        [x.strip() for x in os.getenv(f"BENCHTOP_{env_key}_PACKS", "").split(",") if x.strip()],
        _course_list(manifest, "scenarios", f"BENCHTOP_{env_key}_SCENARIOS"),
        namespace=cid,
    )
    course = Course(id=cid, path=path, manifest=manifest, registry=registry, errors=list(registry.errors))
    if course.live or course.registry.packs:
        course.paths, errors = load_paths(course)
        course.errors += errors
    # A planned course without lessons has nothing for its paths to point at yet;
    # lint_artifacts.py checks them against docs/outline.md until the packs exist.
    return course


def load_paths(course: Course) -> tuple[list[LearningPath], list[str]]:
    f = course.path / "paths.yaml"
    if not f.exists():
        return [], []
    if not course.live and not course.registry.packs:
        # A planned course has no lessons to resolve its steps against yet. The course
        # builder writes paths.yaml from docs/outline.md before the lessons exist and
        # lint_artifacts.py checks it there; it is parsed and served once packs exist.
        return [], []
    try:
        doc = load_yaml(f.read_text())
    except yaml.YAMLError as e:
        return [], [f"{course.id}/paths.yaml: not valid YAML: {e}"]
    return parse_paths(doc, course.registry, course.id)


@dataclass
class Catalog:
    root: Path
    courses: dict[str, Course] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    pack_course: dict[str, str] = field(default_factory=dict)
    roots: list[Path] = field(default_factory=list)
    # Course ids found on disk but not served (disabled, or not in the enabled list).
    skipped: list[str] = field(default_factory=list)

    @classmethod
    def load(cls, root: Path | list[Path], enabled: list[str] | None = None,
             disabled: list[str] | None = None) -> "Catalog":
        """Load every course under ``root`` (one folder or several).

        ``enabled`` serves only those ids; ``disabled`` never serves those ids. The id
        ``builtin`` in ``disabled`` stands for every course in the first folder, so a
        team can serve its own courses and none of the built-in ones.
        """
        roots = [root] if isinstance(root, Path) else list(root)
        cat = cls(root=roots[0], roots=roots)
        off = set(disabled or [])
        builtin_off = "builtin" in off
        found: set[str] = set()
        for n, folder in enumerate(roots):
            if not folder.is_dir():
                cat.errors.append(f"courses folder {folder} does not exist")
                continue
            for f in sorted(folder.glob("*/course.yaml")):
                found.add(f.parent.name)
                if f.parent.name in off or (builtin_off and n == 0):
                    cat.skipped.append(f.parent.name)
                    continue
                try:
                    course = load_course(f.parent)
                except Exception as e:  # one broken course must not take the others down
                    cat.errors.append(f"course {f.parent.name}: {e}")
                    log.exception("failed to load course %s", f.parent)
                    continue
                found.add(course.id)
                if course.id in off or (enabled and course.id not in enabled):
                    cat.skipped.append(course.id)
                    continue
                cat._add(course)
        for cid in sorted((set(enabled or []) | (off - {"builtin"})) - found):
            log.warning("catalog: course %r is enabled or disabled by setting but does not exist", cid)
        return cat._finish()

    def _add(self, course: Course) -> None:
        if course.id in self.courses:
            self.errors.append(f"course {course.id}: defined twice ({course.path})")
            return
        # Lesson ids are "<pack>/<slug>" everywhere (progress, drafts, URLs), so a pack id
        # belongs to exactly one course.
        for pack_id in list(course.registry.packs):
            owner = self.pack_course.get(pack_id)
            if owner:
                self.errors.append(f"course {course.id}: pack {pack_id!r} is already part of course {owner!r}; pack ids must be unique across courses")
                course.registry.packs.pop(pack_id)
            else:
                self.pack_course[pack_id] = course.id
        self.courses[course.id] = course
        self.errors += course.errors

    def _finish(self) -> "Catalog":
        cat = self
        # A planned course's outline items become its packs, so claim their ids now.
        claimed = dict(cat.pack_course)
        for course in cat.courses.values():
            for item in course.manifest.get("outline") or []:
                oid = item.get("id") if isinstance(item, dict) else None
                if not oid:
                    continue
                owner = claimed.setdefault(oid, course.id)
                if owner != course.id:
                    cat.errors.append(f"course {course.id}: outline item {oid!r} is already a pack or outline id in course {owner!r}; rename it before its lessons are written")
        for e in cat.errors:
            log.error("catalog: %s", e)
        return cat

    def ordered(self) -> list[Course]:
        return sorted(self.courses.values(), key=lambda c: (c.manifest.get("order", 100), c.title))

    def course_of(self, lesson_id: str) -> Course | None:
        cid = self.pack_course.get(lesson_id.split("/", 1)[0])
        return self.courses.get(cid) if cid else None

    def lesson(self, lesson_id: str) -> tuple[Course, Lesson] | None:
        course = self.course_of(lesson_id)
        lesson = course.registry.lesson(lesson_id) if course else None
        return (course, lesson) if course and lesson else None

    def reload(self, course: Course) -> None:
        """Re-read a course's lessons and paths (authors editing content)."""
        env_key = course.id.upper().replace("-", "_")
        course.registry.reload_packs([x.strip() for x in os.getenv(f"BENCHTOP_{env_key}_PACKS", "").split(",") if x.strip()])
        # Packs added since startup belong to this course too, unless another course owns the id.
        for pack_id in list(course.registry.packs):
            owner = self.pack_course.setdefault(pack_id, course.id)
            if owner != course.id:
                log.error("catalog: course %s: pack %r is already part of course %r", course.id, pack_id, owner)
                course.registry.packs.pop(pack_id)
        course.paths, errors = load_paths(course)
        for e in errors:
            log.error("catalog: %s", e)
        course.errors = list(course.registry.errors) + errors
