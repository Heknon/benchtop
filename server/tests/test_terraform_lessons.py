"""Every lesson loads, and every mistake case names checks that exist."""
from pathlib import Path

import yaml

from benchtop.engines.terraform.lessons import Registry

ROOT = Path(__file__).resolve().parents[2]


def registry():
    r = Registry(ROOT / "courses" / "terraform")
    r.load()
    return r


def test_lessons_load_with_unique_check_ids():
    lessons = registry().ordered()
    assert len(lessons) >= 40
    for l in lessons:
        if l.kind in ("config", "task"):
            ids = [c["id"] for c in l.checks]
            assert ids and len(ids) == len(set(ids)), l.id
            assert l.solution_files(), l.id


def test_mistakes_reference_real_checks():
    for l in registry().ordered():
        ids = {c["id"] for c in getattr(l, "checks", []) or []}
        for exp in (l.path / "mistakes").glob("*/expect.yaml"):
            want = (yaml.safe_load(exp.read_text()) or {}).get("fail") or []
            assert want, exp
            assert set(want) <= ids, f"{exp}: {set(want) - ids}"
