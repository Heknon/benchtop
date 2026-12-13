"""The catalog, recommended paths and their validation, and the course API."""

import shutil
import textwrap
from pathlib import Path

import pytest
import yaml

from benchtop.catalog import Catalog, hours, parse_paths

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def catalog():
    return Catalog.load(ROOT / "courses")


def test_real_courses_load_without_errors(catalog):
    assert catalog.errors == []
    live = [c.id for c in catalog.ordered() if c.live]
    assert live == ["observability", "rabbitmq", "kafka", "terraform", "redis", "s3"]
    assert {"terraform", "kubernetes", "redis", "s3"} <= set(catalog.courses)


def test_every_live_course_ships_paths_with_hours(catalog):
    for c in catalog.ordered():
        if not c.live:
            continue
        ids = [p.id for p in c.paths]
        assert "full" in ids and "incident-fast-track" in ids, c.id
        for p in c.paths:
            pub = p.public(c.registry)
            assert pub["hours"] > 0 and pub["audience"] and pub["outcomes"], (c.id, p.id)
        full = c.path_by_id("full").public(c.registry)
        assert len(full["lessons"]) == len(c.lessons())  # the full path really is the full course


def test_rabbitmq_has_the_requested_paths(catalog):
    ids = {p.id for p in catalog.courses["rabbitmq"].paths}
    assert ids == {"app-dev-new", "app-dev-experienced", "cluster-operator", "incident-fast-track", "full"}


def test_hours_round_up_to_half_hours():
    assert hours(0) == 0 and hours(1) == 0.5 and hours(30) == 0.5 and hours(31) == 1.0 and hours(95) == 2.0


def doc(text):
    return yaml.safe_load(textwrap.dedent(text))


def test_unknown_pack_module_and_lesson_are_rejected(catalog):
    reg = catalog.courses["rabbitmq"].registry
    paths, errors = parse_paths(doc("""
        paths:
          - {id: ok, title: Fine, steps: [amqp]}
          - {id: bad-pack, title: X, steps: [nope]}
          - id: bad-module
            title: X
            steps: [{pack: amqp, modules: [nope]}]
          - id: bad-lesson
            title: X
            steps: [{pack: amqp, lessons: [first-message, nope]}]
          - id: bad-key
            title: X
            hours: 3
            steps: [amqp]
          - {id: ok, title: Twice, steps: [amqp]}
          - {id: Bad_Id, title: X, steps: [amqp]}
          - {id: empty, title: X, steps: [{pack: amqp, lessons: [first-message], skip: [first-message]}]}
          - {id: otel-pack, title: X, steps: [otel-core]}
    """), reg, "rabbitmq")
    assert [p.id for p in paths] == ["ok"]
    joined = "\n".join(errors)
    for needle in ("no pack 'nope'", "no module 'nope'", "no lesson 'nope'", "unknown key(s): hours", "used twice", "lowercase", "selects no lessons", "no pack 'otel-core'"):
        assert needle in joined, needle


def test_step_selection_keeps_pack_order_and_optional_hours(catalog):
    reg = catalog.courses["rabbitmq"].registry
    paths, errors = parse_paths(doc("""
        paths:
          - id: p
            title: P
            steps:
              - {pack: amqp, lessons: [prefetch, first-message]}
              - {pack: amqp, modules: [publishing], skip: [persistence]}
              - {pack: incidents, lessons: [poison-pill], optional: true}
    """), reg, "rabbitmq")
    assert errors == []
    pub = paths[0].public(reg)
    assert pub["lessons"][:2] == ["amqp/first-message", "amqp/prefetch"]
    assert "amqp/persistence" not in pub["lessons"]
    assert pub["optional"] == ["incidents/poison-pill"] and pub["optional_hours"] == 0.5


def test_broken_paths_file_fails_validate(tmp_path, capsys):
    shutil.copytree(ROOT / "courses" / "rabbitmq", tmp_path / "rabbitmq")
    (tmp_path / "rabbitmq" / "paths.yaml").write_text("paths:\n  - {id: x, title: X, steps: [no-such-pack]}\n")
    from benchtop.__main__ import validate

    assert validate([str(tmp_path)]) == 1
    assert "no-such-pack" in capsys.readouterr().err


def test_planned_course_paths_wait_for_its_lessons(tmp_path, capsys):
    (tmp_path / "later").mkdir()
    (tmp_path / "later" / "course.yaml").write_text(
        "id: later\ntitle: Later\nstatus: planned\noutline:\n  - {id: later-basics, title: Basics}\n"
    )
    (tmp_path / "later" / "paths.yaml").write_text("paths:\n  - {id: x, title: X, steps: [later-basics]}\n")
    from benchtop.__main__ import validate

    assert validate([str(tmp_path)]) == 0
    cat = Catalog.load(tmp_path)
    assert cat.errors == [] and cat.courses["later"].paths == []


def test_duplicate_pack_ids_across_courses_are_an_error(tmp_path):
    for cid in ("a", "b"):
        d = tmp_path / cid
        (d / "lessons" / "shared" / "intro").mkdir(parents=True)
        (d / "course.yaml").write_text(f"id: {cid}\ntitle: {cid}\nengine: static\n")
        (d / "lessons" / "shared" / "pack.yaml").write_text("id: shared\ntitle: Shared\nmodules:\n  - {id: m, title: M, lessons: [intro]}\n")
        (d / "lessons" / "shared" / "intro" / "lesson.md").write_text("---\ntitle: Intro\nkind: read\nminutes: 5\n---\nHello\n")
    cat = Catalog.load(tmp_path)
    assert any("pack 'shared' is already part of course 'a'" in e for e in cat.errors)


def test_course_api_exposes_paths(make_client):
    c = make_client()
    meta = c.get("/api/meta").json()
    rabbit = next(x for x in meta["courses"] if x["id"] == "rabbitmq")
    assert {p["id"] for p in rabbit["paths"]} >= {"app-dev-new", "cluster-operator"}
    assert all(p["hours"] > 0 for p in rabbit["paths"])
    planned = next(x for x in meta["courses"] if x["id"] == "kubernetes")
    assert planned["status"] == "planned" and planned["outline"]

    detail = c.get("/api/courses/rabbitmq").json()
    assert detail["packs_outline"] and detail["paths"][0]["steps"]
    # The Python code editors turn intellisense on from the course's engine_meta.
    from benchtop import intellisense
    for cid in ("rabbitmq", "observability"):
        assert c.get(f"/api/courses/{cid}").json()["engine_meta"]["intellisense"] is intellisense.available()
    one = c.get("/api/courses/rabbitmq/paths/cluster-operator").json()
    assert one["title"] == "Cluster operator" and one["lessons"]
    assert c.get("/api/courses/rabbitmq/paths/nope").status_code == 404
    assert c.get("/api/courses/nope").status_code == 404

    lesson = c.get("/api/lessons/amqp/first-message").json()
    assert lesson["course"] == "rabbitmq" and lesson["engine"] == "rabbitmq" and "AMQP_URL" in str(lesson["env"]) or lesson["env"]
    assert c.get("/api/lessons/otel-core/first-span").json()["course"] == "observability"


def test_path_choice_is_validated(make_client):
    c = make_client()
    assert c.put("/api/progress/path", json={"course": "rabbitmq", "path": "nope"}).status_code in (400, 404)
    assert c.put("/api/progress/path", json={"course": "rabbitmq", "path": "full"}).status_code == 200
    assert c.get("/api/progress").json()["paths"] == {"rabbitmq": "full"}
    assert c.put("/api/progress/path", json={"course": "rabbitmq", "path": None}).status_code == 200
    assert c.get("/api/progress").json()["paths"] == {}


def test_scenarios_are_per_course(make_client):
    c = make_client()
    assert c.get("/api/courses/observability/scenario").status_code == 200
    assert c.get("/api/courses/rabbitmq/scenario").status_code == 200
    assert c.get("/api/courses/terraform/scenario").status_code == 404


def test_planned_outline_ids_cannot_reuse_pack_ids(tmp_path):
    import shutil
    from benchtop.catalog import Catalog

    shutil.copytree(ROOT / "courses" / "rabbitmq", tmp_path / "rabbitmq")
    (tmp_path / "later").mkdir()
    (tmp_path / "later" / "course.yaml").write_text(
        "id: later\ntitle: Later\nstatus: planned\noutline:\n  - {id: amqp, title: Clash}\n  - {id: fine, title: Fine}\n"
    )
    cat = Catalog.load(tmp_path)
    assert any("outline item 'amqp'" in e for e in cat.errors)
    assert not any("'fine'" in e for e in cat.errors)


def test_terraform_course_is_served_by_its_engine(make_client, tmp_path):
    c = make_client(BENCHTOP_TERRAFORM_WORKSPACES=str(tmp_path))
    detail = c.get("/api/courses/terraform").json()
    assert detail["status"] == "live" and {p["id"] for p in detail["paths"]} >= {"new-to-terraform", "full"}
    lesson = c.get("/api/lessons/core/first-apply").json()
    assert lesson["course"] == "terraform" and lesson["engine"] == "terraform"
    assert lesson.get("files") and lesson.get("main_file")
    assert c.get("/api/lessons/terraform-incidents/stuck-lock").json()["course"] == "terraform"
    # Engine routes live under the course, apart from the rabbitmq engine's lesson routes.
    ws = c.get("/api/courses/terraform/lessons/core/first-apply/workspace")
    assert ws.status_code == 200, ws.text


# ---------------------------------------------------------------- choosing courses


def _static_course(root: Path, cid: str, pack: str) -> None:
    (root / cid / "lessons" / pack / "intro").mkdir(parents=True)
    (root / cid / "course.yaml").write_text(textwrap.dedent(f"""\
        id: {cid}
        title: {cid.title()}
        tagline: A team course.
        description: Our own stack.
        engine: static
        status: live
        order: 1
        icon: book
        color: "#336699"
        topics: [team]
        """))
    (root / cid / "lessons" / pack / "pack.yaml").write_text(textwrap.dedent(f"""\
        id: {pack}
        title: Basics
        order: 1
        modules: [{{id: m1, title: Start, lessons: [intro]}}]
        """))
    (root / cid / "lessons" / pack / "intro" / "lesson.md").write_text(
        "---\nkind: read\ntitle: Intro\nminutes: 5\nsummary: Start here.\n---\n\nHello.\n")


def test_disabled_courses_are_not_served(catalog):
    cat = Catalog.load(ROOT / "courses", disabled=["rabbitmq", "redis"])
    assert "rabbitmq" not in cat.courses and "redis" not in cat.courses
    assert "observability" in cat.courses
    assert {"rabbitmq", "redis"} <= set(cat.skipped)
    rabbit_pack = next(p for p, c in catalog.pack_course.items() if c == "rabbitmq")
    assert cat.course_of(f"{rabbit_pack}/anything") is None


def test_a_team_folder_alongside_the_builtin_courses(tmp_path):
    _static_course(tmp_path, "payments", "payments-basics")
    cat = Catalog.load([ROOT / "courses", tmp_path], disabled=["builtin"])
    assert list(cat.courses) == ["payments"]
    assert cat.errors == []
    assert cat.lesson("payments-basics/intro")
    both = Catalog.load([ROOT / "courses", tmp_path])
    assert {"payments", "observability", "rabbitmq"} <= set(both.courses)


def test_disabling_wins_over_enabling(tmp_path):
    _static_course(tmp_path, "payments", "payments-basics")
    cat = Catalog.load([tmp_path], enabled=["payments"], disabled=["payments"])
    assert cat.courses == {}


def test_a_missing_courses_folder_is_reported(tmp_path):
    cat = Catalog.load([tmp_path / "nope"])
    assert any("does not exist" in e for e in cat.errors)


def test_settings_read_several_course_folders(monkeypatch, tmp_path):
    from benchtop.config import Settings

    monkeypatch.setenv("BENCHTOP_COURSES_DIR", f"{ROOT / 'courses'}:{tmp_path}")
    monkeypatch.setenv("BENCHTOP_COURSES_DISABLED", "builtin, redis")
    s = Settings()
    assert s.courses_dirs == [ROOT / "courses", tmp_path]
    assert s.courses_dir == ROOT / "courses"
    assert s.courses_disabled == ["builtin", "redis"]
