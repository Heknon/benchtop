---
title: 503s since the security hardening
summary: "shop returns 503 since the security hardening work. Pods are healthy."
kind: incident
stage: capstone
minutes: 12
concepts: [network-policy, module-sources, modules, routes]
assumes: [openshift/network-policy]
sources:
  - target/terraform-provider-kubernetes/kubernetes/resource_kubernetes_network_policy_v1.go#resourceKubernetesNetworkPolicyV1
incident:
  duration_s: 900
  steady_state: {query: "availability:shop:10", label: "shop availability (10 s)"}
  timeline:
    - {at: {min: 60, max: 150}, fault: true, set: {"ci-apply:module-bump": {}}}
hints:
  - "Pods are Ready and endpoints are populated, yet the router gets no response: list the traffic-filtering objects in `kestrel-shop` with `oc get networkpolicy -n kestrel-shop`."
  - "Inspect the ingress rules of each policy (`oc get networkpolicy -n kestrel-shop -o yaml`) and check which namespace the OpenShift router pods run in (`oc get pods -n openshift-ingress`)."
  - "Trace where those policies came from using `git log --oneline`, `git show`, and the matching CI run in `ci/runs/`."
quiz:
  questions:
    - id: start
      kind: time
      prompt: When did the 503s start? (to the minute)
      tolerance_s: 90
    - id: cause
      prompt: Why does the router get no answer?
      options:
        - {id: deny, label: "A default-deny NetworkPolicy now selects the shop's pods, and the only allow rule admits pods from the same namespace, not the router in openshift-ingress"}
        - {id: route, label: "The Route points at the wrong port"}
        - {id: tls, label: "The router's certificate expired"}
      answer: deny
      explanation: "Kubernetes `NetworkPolicy` is default-deny once any policy selects a pod, and additional policies only union extra allows. `allow-same-namespace` admits traffic from pods inside `kestrel-shop`, but OpenShift's router runs in `openshift-ingress`; its connections are dropped at the network layer, so the router returns `503` even though the pods and endpoints are healthy."
    - id: change
      prompt: Which change brought the policies in?
      options:
        - {id: module, label: "The `modules/project` v1.3.0 bump (SEC-212), applied by CI to every project using the module"}
        - {id: manual, label: "Someone created them with oc"}
        - {id: openshift, label: "An OpenShift update"}
      answer: module
      explanation: "Shared Terraform modules amplify blast radius: bumping `modules/project` to `v1.3.0` rolled the new policies into every project consuming that module in a single CI run. Reviewing module changelogs and promoting version bumps through staging before prod prevents cluster-wide regressions."
    - id: evidence
      kind: evidence
      prompt: Show the policies in the shop's project.
      expect_regex: 'default-deny'
      hint: List the NetworkPolicies in kestrel-shop.
      explanation: "Listing the policies in `kestrel-shop` next to the router's namespace (`openshift-ingress`) proves why healthy pods became unreachable: `default-deny` isolates the namespace, and no ingress rule admits the router."
    - id: fix
      prompt: What's the fix?
      options:
        - {id: allow, label: "modules/project v1.3.1: also allow ingress from namespaces labelled `policy-group.network.openshift.io/ingress`"}
        - {id: remove, label: "Delete the default-deny policy with oc"}
        - {id: revert, label: "Pin every project to v1.2.0 forever"}
      answer: allow
      explanation: "Keep the default-deny baseline and add the missing allow rule in `modules/project` `v1.3.1` matching OpenShift's standard `policy-group.network.openshift.io/ingress` namespace label. Deleting the policy with `oc` only creates drift that the next CI apply immediately restores, and pinning `v1.2.0` indefinitely blocks future security fixes."
---

**From `#shop-ops`, 16:02:** *"Shop has been returning `503 Service Unavailable` since the security hardening change landed. Pods are `Running` and `Ready`, and the Service has endpoints. Is the router broken?"*

External traffic enters `kestrel-shop` through an OpenShift Route served by the cluster router. The chart tracks `shop availability (10 s)` through that router.

> [!NOTE]
> NetworkPolicy is enforced by the cluster's network plugin. If the lab's
> plugin doesn't enforce it, the chart stays green; everything else in this
> incident is real, and the questions can still be answered from the repo
> and the cluster.

Your investigation console opens inside a checkout of `kestrel-platform` with a read-only identity: `git log`, `git show`, `cat ci/runs/<id>.log`, `grep -rn ... ci/runs`, `terraform plan -var-file=prod.tfvars`, `terraform state list`, `oc get`, `oc describe`, `oc logs`, and `jq`. Nothing you run can change the platform.

**How to investigate:** Verify the pods, Service endpoints, and Route in `kestrel-shop`, then inspect what controls traffic between the cluster router and the pods. Correlate the timing of the 503s with `git log` and `ci/runs/` to see exactly what the hardening rollout added to the namespace.

Press **Start incident**. Wait for the fault to land, then trace why healthy pods stopped answering through the router.
