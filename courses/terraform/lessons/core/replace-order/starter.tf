terraform {
  required_providers {
    local = { source = "hashicorp/local", version = "~> 2.9" }
  }
}

variable "app_version" {
  type    = string
  default = "1.0"
}

# The web server reads every file in out/ that matches release-*.conf, so a
# moment with no release file is an outage.
# TODO: upgrades must never leave a moment without a release file.
resource "local_file" "release" {
  filename = "${path.module}/out/release.conf"
  content  = "version=${var.app_version}\n"
}
