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

# The database password for the shop. It's marked sensitive, so it never
# shows in a plan.
# TODO: the security review found it in the state file, twice. Get it out
# of state and plan JSON entirely, and keep the Secret in the cluster.
resource "random_password" "db" {
  length  = 24
  special = false
}

resource "kubernetes_secret_v1" "db" {
  metadata {
    name      = "db"
    namespace = kubernetes_namespace_v1.shop.metadata[0].name
  }
  data = {
    password = random_password.db.result
  }
}

output "db_password" {
  value     = random_password.db.result
  sensitive = true
}
