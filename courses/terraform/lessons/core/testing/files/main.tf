# One team: a database password and the env file that carries it.
terraform {
  required_providers {
    local  = { source = "hashicorp/local", version = "~> 2.9" }
    random = { source = "hashicorp/random", version = "~> 3.9" }
  }
}

variable "name" {
  type        = string
  description = "Team name; used in the file name and contents."
}

variable "dir" {
  type        = string
  description = "Directory the env file goes in."
}

resource "random_password" "db" {
  length  = 20
  special = false
}

resource "local_file" "env" {
  filename        = "${var.dir}/${var.name}.env"
  content         = "TEAM=${var.name}\nDB_PASSWORD=${random_password.db.result}\n"
  file_permission = "0600"
}

output "env_file" {
  value = local_file.env.filename
}
