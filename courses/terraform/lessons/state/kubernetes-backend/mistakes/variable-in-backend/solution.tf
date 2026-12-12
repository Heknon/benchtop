terraform {
  # State lives in Secret tfstate-default-shop. A backend block can't use
  # variables, so the namespace comes from `terraform init -backend-config`.
  backend "kubernetes" {
    secret_suffix = "shop"
    namespace     = "${var.ws}-state"
  }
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
