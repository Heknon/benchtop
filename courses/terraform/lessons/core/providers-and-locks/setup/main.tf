terraform {
  required_providers {
    random = { source = "hashicorp/random", version = "~> 3.7.0" }
    local  = { source = "hashicorp/local", version = "~> 2.9" }
  }
}

resource "random_pet" "name" {
  length = 3
}

output "pet" {
  value = random_pet.name.id
}
