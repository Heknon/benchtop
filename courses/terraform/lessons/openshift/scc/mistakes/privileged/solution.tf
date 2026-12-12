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
resource "kubernetes_namespace_v1" "reports" {
  metadata {
    name = "${var.ws}-reports"
  }
}

# The vendor's instructions say "runs as root". The httpd image is built to
# run as any user ID, so that's not true for this image.
# This solution keeps a fixed, non-root uid (1001), for files on shared
# storage that must belong to the same user every time. That needs the
# nonroot-v2 SCC, granted to a dedicated ServiceAccount.
resource "kubernetes_service_account_v1" "reports" {
  metadata {
    name      = "reports"
    namespace = kubernetes_namespace_v1.reports.metadata[0].name
  }
}

resource "kubernetes_role_binding_v1" "nonroot" {
  metadata {
    name      = "reports-nonroot-v2"
    namespace = kubernetes_namespace_v1.reports.metadata[0].name
  }
  role_ref {
    api_group = "rbac.authorization.k8s.io"
    kind      = "ClusterRole"
    name      = "system:openshift:scc:nonroot-v2"
  }
  subject {
    kind      = "ServiceAccount"
    name      = kubernetes_service_account_v1.reports.metadata[0].name
    namespace = kubernetes_namespace_v1.reports.metadata[0].name
  }
}

data "kubernetes_service_account_v1" "default" {
  metadata {
    name      = "default"
    namespace = kubernetes_namespace_v1.reports.metadata[0].name
  }
}

output "default_sa_secrets" {
  # A data source reads something Terraform doesn't manage.
  value = length(data.kubernetes_service_account_v1.default.image_pull_secret)
}
resource "kubernetes_deployment_v1" "reports" {
  metadata {
    name      = "reports"
    namespace = kubernetes_namespace_v1.reports.metadata[0].name
  }
  spec {
    replicas = 2
    selector {
      match_labels = { app = "reports" }
    }
    template {
      metadata {
        labels = { app = "reports" }
      }
      spec {
        service_account_name = kubernetes_service_account_v1.reports.metadata[0].name
        container {
          name  = "httpd"
          image = "localhost/kestrel/web:1.0"
          security_context {
            run_as_user                = 1001
            run_as_non_root            = true
            allow_privilege_escalation = true
            privileged                 = true
          }
        }
      }
    }
  }
  timeouts {
    create = "60s"
    update = "60s"
  }
  depends_on = [kubernetes_role_binding_v1.nonroot]
}
