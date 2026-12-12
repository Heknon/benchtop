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

# Reads the config back, to build a summary from it. Referring to the
# resource's filename (instead of repeating the path) makes this read wait
# until the file has been written.
data "local_file" "config" {
  filename   = "${path.module}/out/config.txt"
  depends_on = [local_file.config]
}

resource "local_file" "summary" {
  filename = "${path.module}/out/summary.txt"
  content  = "summary of ${data.local_file.config.content}"
}
