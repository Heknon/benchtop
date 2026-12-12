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

# Staging: one replica, the release candidate.
module "app" {
  source    = "../../modules/app"
  ws        = var.ws
  env       = "staging"
}
