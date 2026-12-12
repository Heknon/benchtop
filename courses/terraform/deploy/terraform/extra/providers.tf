# Older versions some lessons start from, so learners can upgrade offline
# (core/providers-and-locks starts on random 3.7.2).
terraform {
  required_providers {
    random = { source = "hashicorp/random", version = "3.7.2" }
  }
}
