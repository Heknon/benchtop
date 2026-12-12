# A config that creates a cluster and configures what runs on it, in one go.
# Run its plan from the command buttons and read the error.
terraform {
  required_providers {
    kubernetes = { source = "hashicorp/kubernetes", version = "~> 3.6" }
    local      = { source = "hashicorp/local", version = "~> 2.5" }
  }
}

variable "ws" {
  type = string
}

# Stands in for "create the cluster": its kubeconfig only exists after apply.
resource "local_file" "kubeconfig" {
  filename = "${path.module}/new-cluster.kubeconfig"
  content  = file("${path.module}/../.lab/kubeconfig")
}

provider "kubernetes" {
  config_path = local_file.kubeconfig.filename
}

resource "kubernetes_manifest" "team" {
  manifest = {
    apiVersion = "v1"
    kind       = "Namespace"
    metadata   = { name = "${var.ws}-platform" }
  }
}
