terraform {
  backend "kubernetes" {
    secret_suffix = "shop"
  }
  required_providers {
    time       = { source = "hashicorp/time", version = "~> 0.14" }
    kubernetes = { source = "hashicorp/kubernetes", version = "~> 3.6" }
  }
}

variable "ws" {
  type = string
}

provider "kubernetes" {
  ignore_annotations = ["^openshift\\.io/sa\\.scc\\.", "^security\\.openshift\\.io/"]
}
resource "kubernetes_namespace_v1" "shop" {
  metadata {
    name = "${var.ws}-shop"
  }
}

resource "kubernetes_config_map_v1" "shop" {
  metadata {
    name      = "shop"
    namespace = kubernetes_namespace_v1.shop.metadata[0].name
  }
  data = {
    currency = "EUR"
  }
}

# Only for the lab's setup: an apply that takes a while, so it can be killed
# mid-run.
variable "slow" {
  type    = bool
  default = false
}

resource "time_sleep" "deploy" {
  count           = var.slow ? 1 : 0
  create_duration = "90s"
}
