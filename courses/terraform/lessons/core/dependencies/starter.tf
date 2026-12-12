terraform {
  required_providers {
    local  = { source = "hashicorp/local", version = "~> 2.9" }
    random = { source = "hashicorp/random", version = "~> 3.9" }
  }
}

resource "random_pet" "release" {}

resource "local_file" "config" {
  filename = "${path.module}/out/config.txt"
  content  = "release=${random_pet.release.id}\n"
}

# TODO: this summary is built from a stale file. Make the read wait for the write.
# Reads the config back, to build a summary from it.
data "local_file" "config" {
  filename = "${path.module}/out/config.txt"
}

resource "local_file" "summary" {
  filename = "${path.module}/out/summary.txt"
  content  = "summary of ${data.local_file.config.content}"
}
