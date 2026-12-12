# modules/app: a kestrel web app with its config, Service and Route.

variable "namespace" {
  type = string
}

variable "image_tag" {
  type = string
}

variable "replicas" {
  type = number
}

variable "feature_flags" {
  type    = string
  default = ""
}

variable "ledger" {
  type        = bool
  default     = false
  description = "Give the app a volume and keep a ledger file on it (payments)."
}

resource "kubernetes_config_map_v1" "config" {
  metadata {
    name      = "web-config"
    namespace = var.namespace
  }
  data = {
    FEATURE_FLAGS = var.feature_flags
  }
}

resource "kubernetes_persistent_volume_claim_v1" "data" {
  count = var.ledger ? 1 : 0
  metadata {
    name      = "data"
    namespace = var.namespace
  }
  spec {
    access_modes = ["ReadWriteOnce"]
    resources {
      requests = { storage = "1Gi" }
    }
  }
  wait_until_bound = false
}

resource "kubernetes_deployment_v1" "web" {
  metadata {
    name      = "web"
    namespace = var.namespace
  }
  spec {
    replicas = var.replicas
    selector {
      match_labels = { app = "web" }
    }
    template {
      metadata {
        labels = { app = "web" }
      }
      spec {
        container {
          name  = "httpd"
          image = "localhost/kestrel/web:${var.image_tag}"
          # payments appends to its ledger before serving.
          command = var.ledger ? ["sh", "-c", "touch /data/ledger.txt && echo \"$(date -u +%FT%TZ) start uid=$(id -u)\" >> /data/ledger.txt && exec run-httpd"] : null
          port {
            name           = "http"
            container_port = 8080
          }
          env_from {
            config_map_ref {
              name = kubernetes_config_map_v1.config.metadata[0].name
            }
          }
          readiness_probe {
            http_get {
              path = "/healthz"
              port = 8080
            }
            period_seconds = 2
          }
          dynamic "volume_mount" {
            for_each = var.ledger ? [1] : []
            content {
              name       = "data"
              mount_path = "/data"
            }
          }
        }
        dynamic "volume" {
          for_each = var.ledger ? [1] : []
          content {
            name = "data"
            persistent_volume_claim {
              claim_name = kubernetes_persistent_volume_claim_v1.data[0].metadata[0].name
            }
          }
        }
      }
    }
  }
  timeouts {
    create = "3m"
    update = "3m"
  }
}

resource "kubernetes_service_v1" "web" {
  metadata {
    name      = "web"
    namespace = var.namespace
  }
  spec {
    selector = { app = "web" }
    port {
      name        = "http"
      port        = 80
      target_port = "http"
    }
  }
}

resource "kubernetes_manifest" "route" {
  manifest = {
    apiVersion = "route.openshift.io/v1"
    kind       = "Route"
    metadata   = { name = "web", namespace = var.namespace }
    spec = {
      to   = { kind = "Service", name = kubernetes_service_v1.web.metadata[0].name }
      port = { targetPort = "http" }
      tls  = { termination = "edge", insecureEdgeTerminationPolicy = "Redirect" }
    }
  }
}
