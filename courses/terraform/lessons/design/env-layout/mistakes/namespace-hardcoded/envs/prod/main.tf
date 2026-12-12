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

# Production: three replicas, the current release (1.1).
module "app" {
  source    = "../../modules/app"
  ws        = var.ws
  env       = "prod"
  replicas  = 3
  image_tag = "1.1"
}
