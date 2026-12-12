"""Pure parts of the check engine: paths, matchers, plan summaries."""
from benchtop.engines.terraform.grader import _one, action_of, counts, matches, path_get, plan_changes, state_resources

OBJ = {
    "metadata": {"name": "web", "annotations": {"openshift.io/sa.scc.uid-range": "1000/10000"}, "labels": {"app": "web"}},
    "spec": {"replicas": "3", "template": {"spec": {"containers": [{"image": "kestrel/web:1.1"}]}}},
}


def test_path_get():
    assert path_get(OBJ, "spec.template.spec.containers[0].image") == "kestrel/web:1.1"
    assert path_get(OBJ, 'metadata.annotations["openshift.io/sa.scc.uid-range"]') == "1000/10000"
    assert path_get(OBJ, "spec.template.spec.containers[3].image") is None
    assert path_get(OBJ, "spec.missing.deeper") is None


def test_one_matchers():
    assert _one(None, None, "x")[0]
    assert not _one("v", None, "x")[0]
    assert _one(None, {"absent": True}, "x")[0]
    assert _one("v", {"absent": False}, "x")[0]
    ok, why = _one(None, {"absent": False}, "x")
    assert not ok and "not set" in why
    assert _one("b", {"in": ["a", "b"]}, "x")[0]
    assert _one(["a", "b"], {"contains": "a"}, "x")[0]
    assert _one({"a": 1, "b": 2}, {"len": 2}, "x")[0]
    assert _one(["b", "a"], ["a", "b"], "x")[0]
    assert _one("3", 3, "replicas")[0]  # numbers stringified by Kubernetes or Terraform
    ok, why = _one("2", 3, "replicas")
    assert not ok and "`replicas` is `2.0`" in why or "`replicas` is `2`" in why


def test_matches_reports_first_mismatch():
    assert matches(OBJ, {"metadata.name": "web", "spec.replicas": 3}) == (True, "")
    ok, why = matches(OBJ, {"metadata.labels.app": "api"})
    assert not ok and "metadata.labels.app" in why
    assert matches({"address": "module.shop.kubernetes_deployment.web"}, {"address": "module.*.kubernetes_deployment.web"})[0]
    assert not matches({"address": "kubernetes_deployment.web"}, {"address": "module.*.kubernetes_deployment.web"})[0]


def test_plan_summaries():
    plan = {"resource_changes": [
        {"address": "a.x", "type": "a", "name": "x", "change": {"actions": ["delete", "create"]}},
        {"address": "a.y", "type": "a", "name": "y", "change": {"actions": ["create", "delete"]}},
        {"address": "a.z", "type": "a", "name": "z", "change": {"actions": ["no-op"], "importing": {"id": "1"}}},
        {"address": "a.w", "type": "a", "name": "w", "previous_address": "a.old", "change": {"actions": ["update"]}},
    ]}
    ch = plan_changes(plan)
    assert [c["action"] for c in ch] == ["replace", "replace", "no-op", "update"]
    assert [c["replace_order"] for c in ch[:2]] == ["delete-first", "create-first"]
    c = counts(ch)
    assert c["replace"] == 2 and c["import"] == 1 and c["move"] == 1
    assert action_of([]) == "no-op"


def test_state_resources_walks_child_modules():
    st = {"resources": [{"address": "a.x", "type": "a"}],
          "child_modules": [{"address": "module.m", "resources": [{"address": "module.m.a.y", "type": "a"}]}]}
    got = state_resources(st)
    assert [r["address"] for r in got] == ["a.x", "module.m.a.y"]
    assert got[1]["module"] == "module.m"
