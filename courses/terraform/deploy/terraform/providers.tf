# Every provider a lesson may use, pinned. The image build runs
# `terraform providers mirror` on this file, and learners' `terraform init`
# installs from that mirror: no registry access while you learn.
terraform {
  required_providers {
    kubernetes = { source = "hashicorp/kubernetes", version = "3.6.0" }
    helm       = { source = "hashicorp/helm", version = "3.3.0" }
    random     = { source = "hashicorp/random", version = "3.9.1" }
    null       = { source = "hashicorp/null", version = "3.3.2" }
    local      = { source = "hashicorp/local", version = "2.9.1" }
    time       = { source = "hashicorp/time", version = "0.14.2" }
    tls        = { source = "hashicorp/tls", version = "4.4.2" }
  }
}
