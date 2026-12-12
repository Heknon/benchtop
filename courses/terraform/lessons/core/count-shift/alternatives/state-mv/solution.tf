terraform {
  required_providers {
    local  = { source = "hashicorp/local", version = "~> 2.9" }
    random = { source = "hashicorp/random", version = "~> 3.9" }
  }
}

variable "teams" {
  type    = list(string)
  default = ["shop", "payments"]
}

# Each team gets a generated database password. Replacing it locks the team out.
resource "random_password" "db" {
  for_each = toset(var.teams)
  length   = 20
  special  = false
}

resource "local_file" "credentials" {
  for_each        = toset(var.teams)
  filename        = "${path.module}/out/${each.key}.env"
  content         = "DB_PASSWORD=${random_password.db[each.key].result}\n"
  file_permission = "0600"
}

