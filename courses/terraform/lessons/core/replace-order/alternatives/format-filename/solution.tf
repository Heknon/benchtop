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
resource "local_file" "release" {
  # A unique name per version: the new file can exist next to the old one.
  filename = format("%s/out/release-%s.conf", path.module, var.app_version)
  content  = join("\n", ["version=${var.app_version}", ""])

  lifecycle {
    create_before_destroy = true
  }
}
