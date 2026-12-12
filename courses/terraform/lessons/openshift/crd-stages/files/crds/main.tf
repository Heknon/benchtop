# A separate root configuration, with its own state, for the cluster's
# CustomResourceDefinitions. The Run button applies this one first.
terraform {
  required_providers {
    kubernetes = { source = "hashicorp/kubernetes", version = "~> 3.6" }
  }
}

variable "ws" {
  type = string
}

provider "kubernetes" {}

# TODO: the CRD goes here.
