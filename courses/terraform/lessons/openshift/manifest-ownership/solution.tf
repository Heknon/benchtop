terraform {
  required_providers {
    kubernetes = { source = "hashicorp/kubernetes", version = "~> 3.6" }
  }
}

variable "ws" {
  type = string
}

provider "kubernetes" {
  ignore_annotations = ["^openshift\\.io/sa\\.scc\\.", "^security\\.openshift\\.io/"]
}
locals {
  namespace = "${var.ws}-shop"
}

# Someone created this Route by hand last year (`oc create route`), then
# tuned its timeout with `oc annotate`. It's now Terraform's job.
import {
  to = kubernetes_manifest.route
  id = "apiVersion=route.openshift.io/v1,kind=Route,namespace=${local.namespace},name=web"
}

resource "kubernetes_manifest" "route" {
  manifest = {
    apiVersion = "route.openshift.io/v1"
    kind       = "Route"
    metadata = {
      name      = "web"
      namespace = local.namespace
      annotations = {
        "haproxy.router.openshift.io/timeout" = "30s"
      }
    }
    spec = {
      to = { kind = "Service", name = "web" }
      tls = {
        termination                   = "edge"
        insecureEdgeTerminationPolicy = "Redirect"
      }
    }
  }

  # oc annotate owns the timeout annotation. Take it over, on purpose.
  field_manager {
    force_conflicts = true
  }

  # The router writes spec.host; don't treat it as drift.
  computed_fields = ["metadata.annotations", "metadata.labels", "spec.host"]
}
