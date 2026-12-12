---
title: Lock down a project, keep the Route
summary: Add a default-deny NetworkPolicy and the one allow rule that keeps the OpenShift router able to reach the app.
kind: config
stage: failure
minutes: 10
concepts: [network-policy]
assumes: [openshift/deploy-app]
sources:
  - target/terraform-provider-kubernetes/kubernetes/resource_kubernetes_network_policy_v1.go#resourceKubernetesNetworkPolicyV1
runtime: {timeout: 240}
commands:
  - oc get networkpolicy -n {ws}-shop
  - oc get namespace openshift-ingress --show-labels
  - oc run -n {ws}-batch probe --rm -i --restart=Never --image=localhost/kestrel/web:1.0 --command -- curl -s -m 4 -o /dev/null -w '%{http_code}\n' http://web.{ws}-shop/
checks:
  - id: deny
    type: k8s
    title: The shop project denies ingress by default
    kind: networkpolicy
    namespace: "{ws}-shop"
    expect:
      spec.podSelector.matchLabels: {absent: true}
      spec.podSelector.matchExpressions: {absent: true}
      spec.ingress: {absent: true}
      spec.policyTypes: [Ingress]
    hint: "A policy with an empty `pod_selector {}`, `policy_types = [\"Ingress\"]` and no `ingress` rules selects every pod and allows nothing."
  - id: router
    type: http
    title: HTTPS through the router still serves the shop
    scheme: https
    host: "web-{ws}-shop.{apps}"
    contains: Kestrel shop
    retries: 40  # a new Route can take a while to reach the router
    hint: "A 503 after adding the deny policy means the router can't reach the pods. The router runs in `openshift-ingress`; allow from that namespace, on the pods' port (8080, not the Service's 80)."
  - id: neighbours
    type: probe
    title: A pod in the batch project is refused
    run: |
      call() { oc run -n $WS-batch "probe-$RANDOM" --rm -i --restart=Never --image=localhost/kestrel/web:1.0 \
                 --command -- curl -s -m 4 -o /dev/null -w '%{http_code}' "$1" 2>/dev/null | grep -o '^[0-9][0-9][0-9]' | head -1; }
      if [ "$(call http://web.tf-lab-canary:8080/)" = 200 ]; then
        echo "Note: this cluster's network plugin doesn't enforce NetworkPolicy (the lab's deny-all canary answered), so only the policies' content is checked."
        exit 0
      fi
      got=$(call http://web.$WS-shop/)
      echo "batch -> shop: ${got:-no answer}"
      [ "$got" != 200 ]
    timeout: 120
    fail: A pod in `{ws}-batch` reached the shop. An allow rule is wider than it looks; an empty `namespace_selector {}` means *every* namespace.
  - id: scope
    type: probe
    title: No allow rule admits every namespace
    run: |
      oc get networkpolicy -n $WS-shop -o json | jq -e '
        [.items[] | .metadata.name as $n | .spec.ingress[]? |
         select((has("from") | not) or (.from | length == 0) or any(.from[]; . == {} or (.namespaceSelector == {} and (has("podSelector") | not)))) | $n]
        | if length == 0 then true else ("too wide: " + join(", ") | halt_error) end' >/dev/null
    fail: An ingress rule has no `from`, or a `from` with an empty `namespace_selector {}`. Both mean *every* namespace, so the deny-all no longer denies anything. Select the router's namespace by its label.
  - id: pod-port
    type: probe
    title: Allow rules name the pods' port, not the Service's
    run: |
      oc get networkpolicy -n $WS-shop -o json | jq -e '[.items[].spec.ingress[]?.ports[]?.port | tostring] | all(. != "80")' >/dev/null
    fail: A rule allows port 80, the Service's port. NetworkPolicy sees the packet after the Service translated it, on the pod's port (8080), so the router is still refused.
  - id: clean
    type: plan
    title: The plan is clean
    no_changes: true
hints:
  - "Start with the deny-all policy and press **Run**: the Route answers 503. That's the rule doing its job, on the router too."
  - "`oc get namespace openshift-ingress --show-labels`: OpenShift labels it `policy-group.network.openshift.io/ingress`. A `namespace_selector` on that label admits the router and nothing else."
  - "NetworkPolicy ports are the **pod's** port (8080). The Service's port 80 is translated before the policy sees the packet."
---

By default, pod networking in Kubernetes and OpenShift is open: any pod in `{ws}-batch` can connect directly to pods in `{ws}-shop`. A **NetworkPolicy** locks a namespace down using two rules:

- **Selection triggers isolation**: the moment *any* `Ingress` policy selects a pod, that pod refuses all incoming traffic unless explicitly permitted.
- **Policies are additive**: there is no "deny" rule; policies only union together what they allow.

That is why the standard baseline splits cleanly into two `kubernetes_network_policy_v1` resources: a **default-deny** policy that isolates every pod in the namespace, and narrow **allow** policies for the traffic you actually want.

## Keeping the OpenShift router working

On OpenShift, external HTTP/HTTPS requests do not arrive directly at your pods — they come from the **router** pods running in the `openshift-ingress` namespace. The instant you apply a default-deny policy, the router is blocked along with every other namespace, and users hit **503 Service Unavailable**.

OpenShift labels `openshift-ingress` with `policy-group.network.openshift.io/ingress` (empty string value) so NetworkPolicies can allow the router without admitting any other project. (On clusters where the router uses host networking, the label is `policy-group.network.openshift.io/host-network`.)

```hcl
# 1. Isolate every pod in the namespace for Ingress
resource "kubernetes_network_policy_v1" "deny_all" {
  metadata {
    name      = "deny-all"
    namespace = kubernetes_namespace_v1.payments.metadata[0].name
  }
  spec {
    pod_selector {} # empty pod_selector matches all pods in this namespace
    policy_types = ["Ingress"]
  }
}

# 2. Allow only the OpenShift router to reach the app on its container port
resource "kubernetes_network_policy_v1" "allow_router" {
  metadata {
    name      = "allow-from-router"
    namespace = kubernetes_namespace_v1.payments.metadata[0].name
  }
  spec {
    pod_selector {
      match_labels = { app = "payments" }
    }
    policy_types = ["Ingress"]
    ingress {
      from {
        namespace_selector {
          match_labels = { "policy-group.network.openshift.io/ingress" = "" }
        }
      }
      ports {
        port     = "8080" # container port, not Service port
        protocol = "TCP"
      }
    }
  }
}
```

## Production hazards

- **Empty `namespace_selector {}` admits every namespace**: Just as an empty `pod_selector {}` matches every pod, an empty `namespace_selector {}` (or an `ingress` block with no `from`) matches *every* namespace in the cluster — quietly undoing your default-deny policy.
- **Match the pod port, not the Service port**: NetworkPolicy inspects traffic *after* the Service translates port `80` to the pod's `target_port` (`8080`). Writing `port = "80"` leaves the router blocked.

> [!NOTE]
> NetworkPolicy is enforced by the cluster's network plugin. If this lab's plugin does not enforce it, the check reports that and grades your policies' specs instead.

## Do it

Your starter `main.tf` deploys the `web` app (`app = "web"`, container port `8080`, Service port `80`, and a Route) in `{ws}-shop`, alongside a neighbouring `{ws}-batch` namespace.

1. Run `oc get namespace openshift-ingress --show-labels` to confirm the router namespace's label.
2. Add a default-deny `kubernetes_network_policy_v1` in `{ws}-shop` (`pod_selector {}`, `policy_types = ["Ingress"]`, no `ingress` block).
3. Add an allow `kubernetes_network_policy_v1` in `{ws}-shop` that permits TCP traffic on port `8080` to `app = "web"` pods from the `openshift-ingress` label only.
4. Press **Run**, then verify with `oc get networkpolicy -n {ws}-shop` and the `{ws}-batch` probe command that the Route still serves `Kestrel shop` while `{ws}-batch` is blocked.
