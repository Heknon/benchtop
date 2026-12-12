"""The investigation console: read-only commands and pipes, nothing else."""
import pytest

from benchtop.engines.terraform.scenario import ConsoleRefused, parse_console


@pytest.mark.parametrize("line,segments", [
    ("git log --oneline -5", [["git", "log", "--oneline", "-5"]]),
    ("oc get deploy -n kestrel-shop -o yaml | grep image", [["oc", "get", "deploy", "-n", "kestrel-shop", "-o", "yaml"], ["grep", "image"]]),
    ("terraform state list", [["terraform", "state", "list"]]),
    ("terraform workspace show", [["terraform", "workspace", "show"]]),
    ("oc auth can-i create leases -n tf-state", [["oc", "auth", "can-i", "create", "leases", "-n", "tf-state"]]),
    ("grep -r 'replicas' modules", [["grep", "-r", "replicas", "modules"]]),
    ("echo '$(id)'", [["echo", "$(id)"]]),  # quoted: stays text, re-quoted before the shell sees it
])
def test_allowed(line, segments):
    assert parse_console(line) == segments


@pytest.mark.parametrize("line,why", [
    ("", "Type a command"),
    ("terraform apply -auto-approve", "read-only"),
    ("terraform state rm module.shop", "allows only"),
    ("terraform force-unlock 1234", "read-only"),
    ("oc delete pod x", "read-only"),
    ("oc rollout restart deploy/web", "allows only"),
    ("oc get pods --kubeconfig /etc/tf-lab/admin.kubeconfig", "refused|isn't allowed|not allowed"),
    ("oc get pods --as system:admin", "refused|isn't allowed|not allowed"),
    ("git -c core.pager=sh log", "refused|isn't allowed|not allowed"),
    ("git diff --output=x", "refused|isn't allowed|not allowed"),
    ("terraform plan -chdir=modules", "refused|isn't allowed|not allowed"),
    ("cat /etc/passwd", "path|isn't allowed|not allowed"),
    ("cat ../../secret", "path|isn't allowed|not allowed"),
    ("ls ~", "path|isn't allowed|not allowed"),
    ("git log; rm -rf .", "Only single commands"),
    ("git log && oc get pods", "Only single commands"),
    ("cat README.md > out", "Only single commands"),
    ("git log |", "Empty command"),
    ("bash -c id", "isn't available"),
    ("curl http://x", "isn't available"),
    ("echo 'unterminated", "Couldn't parse"),
])
def test_refused(line, why):
    import re
    with pytest.raises(ConsoleRefused) as e:
        parse_console(line)
    assert re.search(why, str(e.value)), str(e.value)
