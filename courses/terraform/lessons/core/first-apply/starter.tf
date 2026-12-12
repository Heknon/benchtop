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

# A random two-word name, generated once and then remembered in state.
resource "random_pet" "name" {
  length = 2
}

# TODO: add a local_file resource named "pet" that writes the pet's name
# (random_pet.name.id) to pet.txt in this directory (path.module).

# TODO: add an output named "pet_name" with the pet's name.
