variable "image_tag" {
  type        = string
  description = "Tag of localhost/kestrel/web to run."
}

variable "replicas" {
  type    = number
  default = 2
}

variable "feature_flags" {
  type    = string
  default = ""
}

variable "labels" {
  type    = map(string)
  default = {}
}
