"""Lesson packs: folders of lessons loaded at start (and on change, with BENCHTOP_RELOAD).

Layout::

    plugins/lessons/<pack>/pack.yaml          id, title, description, order, modules
    plugins/lessons/<pack>/<slug>/lesson.md   front matter + prose
        starter.tf / solution.tf              the main editable file (workspace name: `file`, default main.tf)
        files/                                more workspace files the learner sees and may edit
        solution/                             files the reference solution adds or replaces
        setup/                                files present while `setup.run` builds the starting point
        commands.sh                           reference solution of a task lesson
        variants/<name>/                      module variants a `test` check runs against
    plugins/scenarios/<id>/                   shared scenarios (incidents, experiments)

Nothing here knows about a particular lesson: adding one never touches platform code.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from ...reloading import Reloader, load_yaml

log = logging.getLogger("benchtop.terraform.lessons")

FRONT_MATTER = re.compile(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", re.S)
LANG = {".tf": "hcl", ".tfvars": "hcl", ".hcl": "hcl", ".yaml": "yaml", ".yml": "yaml", ".json": "json", ".sh": "shell", ".md": "markdown", ".tpl": "text", ".txt": "text"}
SKIP = {".terraform", ".lab", ".home", "__pycache__"}
MAX_FILE = 256 * 1024

DEFAULT_RUN = "terraform init -input=false && terraform apply -auto-approve -input=false"


def language(name: str) -> str:
    return LANG.get(Path(name).suffix, "text")


def read_tree(root: Path) -> dict[str, str]:
    """All text files under root, keyed by relative path."""
    out: dict[str, str] = {}
    if not root.is_dir():
        return out
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root)
        if p.is_file() and not (set(rel.parts) & SKIP) and p.stat().st_size <= MAX_FILE:
            try:
                out[str(rel)] = p.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
    return out


@dataclass
class Lesson:
    pack: str
    module: str
    slug: str
    path: Path
    meta: dict
    body: str
    order: int = 0

    @property
    def id(self) -> str:
        return f"{self.pack}/{self.slug}"

    @property
    def kind(self) -> str:
        return str(self.meta.get("kind", "config"))

    @property
    def title(self) -> str:
        return str(self.meta.get("title", self.slug))

    @property
    def checks(self) -> list[dict]:
        return [c for c in self.meta.get("checks") or [] if isinstance(c, dict)]

    @property
    def main_file(self) -> str:
        return str(self.meta.get("file", "main.tf"))

    @property
    def run_command(self) -> str:
        return str(self.meta.get("run", DEFAULT_RUN)).strip()

    @property
    def setup(self) -> dict:
        return self.meta.get("setup") or {}

    @property
    def runtime(self) -> dict:
        return self.meta.get("runtime") or {}

    def starter_files(self) -> dict[str, str]:
        """What the learner starts with: files/ plus starter.* under its workspace name."""
        files = read_tree(self.path / "files")
        starter = next(iter(sorted(self.path.glob("starter.*"))), None)
        if starter is not None:
            files[self.main_file] = starter.read_text(encoding="utf-8")
        return files

    def solution_files(self) -> dict[str, str]:
        files = self.starter_files()
        files.update(read_tree(self.path / "solution"))
        sol = next(iter(sorted(self.path.glob("solution.*"))), None)
        if sol is not None and sol.suffix != ".sh":
            files[self.main_file] = sol.read_text(encoding="utf-8")
        return files

    def solution_commands(self) -> list[str]:
        p = self.path / "commands.sh"
        if not p.exists():
            return []
        return [l for l in p.read_text(encoding="utf-8").splitlines() if l.strip() and not l.lstrip().startswith("#")]

    def outline(self) -> dict:
        m = self.meta
        return {
            "id": self.id, "slug": self.slug, "pack": self.pack, "module": self.module, "title": self.title,
            "summary": m.get("summary", ""), "kind": self.kind, "minutes": m.get("minutes", 10),
            "concepts": m.get("concepts") or [], "assumes": m.get("assumes") or [], "stage": m.get("stage", ""),
        }

    def public(self) -> dict:
        """Everything the browser may see: no answers, no solution, no hidden check parameters."""
        m = self.meta
        quiz = None
        if isinstance(m.get("quiz"), dict):
            quiz = {"questions": [_public_question(q) for q in m["quiz"].get("questions") or []]}
        files = self.starter_files()
        exp = m.get("experiment") or None
        inc = m.get("incident") or None
        console = m.get("console") or {}
        return self.outline() | {
            "body": self.body,
            "checks": [{"id": c["id"], "title": c.get("title", c["id"]), "type": c["type"]} for c in self.checks],
            "hints": m.get("hints") or [],
            "files": [{"path": k, "language": language(k), "content": v} for k, v in files.items()],
            "main_file": self.main_file if files else None,
            "run": self.run_command if self.kind == "config" else None,
            "commands": m.get("commands") or [],  # quick buttons (plan, state list, ...)
            "console": {"examples": console.get("examples") or []} if self.kind in ("task", "incident", "config") else None,
            "quiz": quiz,
            "needs_setup": bool(self.setup) or self.kind in ("config", "task"),
            "experiment": {k: exp.get(k) for k in ("hypothesis", "baseline_s", "duration_s", "recovery_s", "steady_state") if k in exp} if exp else None,
            "incident": {k: inc.get(k) for k in ("duration_s", "brief") if k in inc} if inc else None,
            "sources": m.get("sources") or [],
            "runtime": {"timeout": self.runtime.get("timeout")},
        }


def _public_question(q: dict) -> dict:
    keep = {"id", "prompt", "multiple", "input", "kind", "placeholder"}
    out = {k: v for k, v in q.items() if k in keep}
    if q.get("options"):
        out["options"] = [{"id": str(o["id"]), "label": o["label"]} for o in q["options"]]
    return out


@dataclass
class Pack:
    id: str
    path: Path
    manifest: dict
    modules: list[dict] = field(default_factory=list)

    @property
    def order(self) -> int:
        return int(self.manifest.get("order", 100))

    def public(self, lessons: dict[str, Lesson]) -> dict:
        return {
            "id": self.id, "title": self.manifest.get("title", self.id), "description": self.manifest.get("description", ""),
            "order": self.order, "icon": self.manifest.get("icon"),
            "modules": [{
                "id": m["id"], "title": m.get("title", m["id"]), "description": m.get("description", ""),
                "lessons": [lessons[f"{self.id}/{s}"].outline() for s in m.get("lessons") or [] if f"{self.id}/{s}" in lessons],
            } for m in self.modules],
        }


class Registry:
    def __init__(self, root: Path, only: list[str] | None = None):
        self.root = root
        self.only = only or []
        self.packs: dict[str, Pack] = {}
        self.lessons: dict[str, Lesson] = {}
        self.errors: list[str] = []
        self._stamp = 0.0
        self._reloader = Reloader(self._reload_if_changed, f"{root.name} lessons")

    def stamp(self) -> float:
        base = self.root / "lessons"
        return max((p.stat().st_mtime for p in base.rglob("*") if p.is_file()), default=0.0) if base.exists() else 0.0

    def maybe_reload(self) -> None:
        """Re-read the lessons if any file changed, in the background (see reloading.py)."""
        self._reloader.poke()

    def _reload_if_changed(self) -> None:
        if self.stamp() != self._stamp:
            self.load()

    def load(self) -> None:
        packs: dict[str, Pack] = {}
        lessons: dict[str, Lesson] = {}
        errors: list[str] = []
        base = self.root / "lessons"
        for manifest in sorted(base.glob("*/pack.yaml")) if base.exists() else []:
            pid = manifest.parent.name
            if self.only and pid not in self.only:
                continue
            try:
                data = load_yaml(manifest.read_text()) or {}
            except yaml.YAMLError as e:
                errors.append(f"{manifest}: {e}")
                continue
            pack = Pack(pid, manifest.parent, data, data.get("modules") or [])
            packs[pid] = pack
            n = 0
            for mod in pack.modules:
                for slug in mod.get("lessons") or []:
                    path = manifest.parent / slug / "lesson.md"
                    if not path.exists():
                        errors.append(f"{pid}/{slug}: listed in pack.yaml but has no lesson.md")
                        continue
                    m = FRONT_MATTER.match(path.read_text(encoding="utf-8"))
                    if not m:
                        errors.append(f"{pid}/{slug}: no front matter")
                        continue
                    try:
                        meta = load_yaml(m.group(1)) or {}
                    except yaml.YAMLError as e:
                        errors.append(f"{pid}/{slug}: {e}")
                        continue
                    lessons[f"{pid}/{slug}"] = Lesson(pid, mod["id"], slug, path.parent, meta, m.group(2).strip(), n)
                    n += 1
        self.packs = dict(sorted(packs.items(), key=lambda kv: kv[1].order))
        self.lessons = lessons
        self.errors = errors
        self._stamp = self.stamp()
        for e in errors:
            log.warning("%s", e)

    def course(self) -> list[dict]:
        return [p.public(self.lessons) for p in self.packs.values()]

    def ordered(self) -> list[Lesson]:
        out = []
        for p in self.packs.values():
            for m in p.modules:
                out += [self.lessons[f"{p.id}/{s}"] for s in m.get("lessons") or [] if f"{p.id}/{s}" in self.lessons]
        return out

    def get(self, lesson_id: str) -> Lesson | None:
        return self.lessons.get(lesson_id)


def expand(value: Any, values: dict[str, str]) -> Any:
    """`{ws}`, `{apps}` and friends in strings, recursively; unknown names are left alone."""
    if isinstance(value, str):
        return re.sub(r"\{(\w+)\}", lambda m: str(values.get(m.group(1), m.group(0))), value)
    if isinstance(value, list):
        return [expand(v, values) for v in value]
    if isinstance(value, dict):
        return {expand(k, values) if isinstance(k, str) else k: expand(v, values) for k, v in value.items()}
    return value
