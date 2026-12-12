terraform {
  required_providers {
    local  = { source = "hashicorp/local", version = "~> 2.9" }
    random = { source = "hashicorp/random", version = "~> 3.9" }
  }
}

variable "teams" {
  type    = list(string)
  default = ["shop", "legacy", "payments"]
}

# TODO: the legacy team was shut down. Remove it, and nothing else.

# Each team gets a generated database password. Replacing it locks the team out.
resource "random_password" "db" {
  count   = length(var.teams)
  length  = 20
  special = false
}

resource "local_file" "credentials" {
  count           = length(var.teams)
  filename        = "${path.module}/out/${var.teams[count.index]}.env"
  content         = "DB_PASSWORD=${random_password.db[count.index].result}\n"
  file_permission = "0600"
}
