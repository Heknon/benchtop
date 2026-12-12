---
title: Yesterday's config change isn't live
summary: "We changed shop's FEATURE_FLAGS yesterday; the app still serves the old value."
kind: incident
stage: capstone
minutes: 10
concepts: [secrets-config, helm-drift]
assumes: [openshift/config-rollout]
sources:
  - target/terraform-provider-kubernetes/kubernetes/resource_kubernetes_config_map_v1_data.go#resourceKubernetesConfigMapV1Data
incident:
  duration_s: 600
  timeline:
    - {at: {min: 45, max: 120}, fault: true, set: {"ci-apply:configmap-only": {}}}
hints:
  - "Verify whether the change reached the cluster at all: inspect `oc get configmap web-config -n kestrel-shop -o yaml` and match it against the latest CI log in `ci/runs/`."
  - "Check how `web` consumes `web-config`: run `oc get deploy web -n kestrel-shop -o yaml` and read the container's `envFrom` / `env` configuration."
  - "Compare the CI run timestamp against when the current pods actually started: `oc get pods -n kestrel-shop -o custom-columns=NAME:.metadata.name,STARTED:.status.startTime`."
quiz:
  questions:
    - id: start
      kind: time
      prompt: When did the ConfigMap change? (to the minute)
      tolerance_s: 90
    - id: reached
      kind: evidence
      prompt: Show that the new value is in the cluster.
      expect_regex: 'checkout-v2=on'
      hint: The value is in the ConfigMap the Deployment reads.
      explanation: "Checking the live ConfigMap first rules out a failed or skipped apply: `checkout-v2=on` is already in `kestrel-shop`, proving the gap is between the ConfigMap and the running containers."
    - id: cause
      prompt: Why do the pods still use the old value?
      options:
        - {id: env, label: "FEATURE_FLAGS comes in through `env_from`, read once when a container starts; the ConfigMap changed but the pod template didn't, so nothing restarted"}
        - {id: cache, label: "The router caches responses"}
        - {id: failed, label: "The apply failed half-way"}
      answer: env
      explanation: "Kubernetes resolves ConfigMap-backed environment variables (`env` / `envFrom`) once when a container starts and passes them into the process environment. Editing a ConfigMap does not change `spec.template` on the Deployment, so the Deployment controller sees no diff and never triggers a rollout."
    - id: proof
      prompt: Which observation proves it?
      options:
        - {id: start, label: "The pods' `startTime` is earlier than the CI run that changed the ConfigMap"}
        - {id: events, label: "There are no events in the namespace"}
        - {id: image, label: "The image tag is unchanged"}
      answer: start
      explanation: "Comparing each pod's `.status.startTime` against the CI apply timestamp is conclusive: a container that started before the ConfigMap was updated could not have read the new environment variable, regardless of image tag or namespace events."
    - id: fix
      prompt: What makes the next config change go live by itself?
      options:
        - {id: hash, label: "A pod-template annotation with a hash of the ConfigMap's data, so a data change rolls the Deployment"}
        - {id: restart, label: "`oc rollout restart` after every config change"}
        - {id: volume, label: "Nothing can; config changes always need a manual restart"}
      answer: hash
      explanation: "Adding a pod-template annotation such as `sha256(jsonencode(kubernetes_config_map_v1.web_config.data))` couples the Deployment's template to the ConfigMap's contents: whenever data changes, the annotation changes and Kubernetes performs a rolling restart automatically. Manual `oc rollout restart` steps break declarative delivery and are inevitably forgotten."
---

**From `#shop-ops`, 09:30:** *"We turned `checkout-v2` on in `FEATURE_FLAGS` in prod yesterday. The CI pipeline went green, but the live app still behaves as if the flag is off."*

The `web` Deployment in `kestrel-shop` serves traffic using configuration managed by `kestrel-platform`. Because the service stays healthy and keeps returning `200`s, there is no availability drop chart—the problem is a silent gap between what CI applied and what the running containers are serving.

Your investigation console opens inside a checkout of `kestrel-platform` with a read-only identity: `git log`, `cat ci/runs/<id>.log`, `grep -rn ... ci/runs`, `terraform plan -var-file=prod.tfvars`, `terraform state list`, `oc get`, `oc describe`, `oc logs`, and `jq`. Nothing you run can change the platform.

**How to investigate:** Walk the delivery chain in order. First verify whether the new flag value actually landed in the cluster, then inspect how `deploy/web` loads `FEATURE_FLAGS`, and finally compare the CI run timestamp against the age and start time of the running pods.

Press **Start incident**. Wait a moment for the pipeline run to land, then trace why a green apply did not take effect live.
