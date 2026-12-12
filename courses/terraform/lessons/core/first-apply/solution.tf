terraform {
  required_providers {
    random = {
      source  = "hashicorp/random"
      version = "~> 3.9"
    }
    local = {
      source  = "hashicorp/local"
      version = "~> 2.9"
    }
  }
}

resource "random_pet" "name" {
  length = 2
}

resource "local_file" "pet" {
  filename = "${path.module}/pet.txt"
  content  = random_pet.name.id
}

output "pet_name" {
  value = random_pet.name.id
}
