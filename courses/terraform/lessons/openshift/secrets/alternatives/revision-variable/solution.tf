terraform {
  required_providers {
    kubernetes = { source = "hashicorp/kubernetes", version = "~> 3.6" }
    random     = { source = "hashicorp/random", version = "~> 3.7" }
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

# An ephemeral resource exists only while Terraform runs: its value is never
# written to state or to a saved plan.
variable "password_revision" {
  description = "Bump to rotate the database password."
  type        = number
  default     = 1
}

ephemeral "random_password" "db" {
  length           = 32
  override_special = "-_"
}

# data_wo is write-only: sent to the API server, never stored. Terraform
# can't compare it with anything, so data_wo_revision says when to send it
# again. Bump it to rotate the password.
resource "kubernetes_secret_v1" "db" {
  metadata {
    name      = "db"
    namespace = kubernetes_namespace_v1.shop.metadata[0].name
  }
  data_wo = {
    password = ephemeral.random_password.db.result
  }
  data_wo_revision = var.password_revision
}
