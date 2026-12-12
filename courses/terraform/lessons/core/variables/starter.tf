terraform {
  required_providers {
    local = { source = "hashicorp/local", version = "~> 2.9" }
  }
}

variable "env" {
  type        = string
  description = "Environment name, used as a prefix."
}

# TODO: declare `teams`: a list of objects with a `name` (string), `members`
# (list of strings) and an optional `tier` (string) that defaults to "standard".

locals {
  # TODO: build a map keyed by team name, each value an object with
  # `size` (number of members) and `tier`. Use a `for` expression.
  by_name = {}
}

resource "local_file" "teams" {
  filename = "${path.module}/out/teams.json"
  content  = jsonencode(local.by_name)
}

# TODO: output `by_name` (the map) and `prefix` ("<env>-kestrel").
