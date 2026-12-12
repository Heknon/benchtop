# The shop's platform config, with state in the cluster (kubernetes backend).
terraform {
  required_providers {
    kubernetes = { source = "hashicorp/kubernetes", version = "~> 3.6" }
  }
  backend "kubernetes" {
    secret_suffix = "shop"
    # namespace comes from -backend-config="namespace=<ws>-state"
  }
}

variable "ws" {
  type = string
}

provider "kubernetes" {
  ignore_annotations = ["^openshift\\.io/sa\\.scc\\.", "^security\\.openshift\\.io/"]
}

resource "kubernetes_config_map_v1" "env" {
  metadata {
    name      = "environment-${terraform.workspace}"
    namespace = "${var.ws}-state"
  }
  data = {
    name = terraform.workspace
  }
}
