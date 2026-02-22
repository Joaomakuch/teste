variable "aws_region" {
  type    = string
  default = "us-east-1"
}

variable "ghcr_username" {
  type = string
}

variable "ghcr_token" {
  type      = string
  sensitive = true
}

variable "ghcr_image" {
  type = string
}

variable "desired_count" {
  type    = number
  default = 1
}

variable "stats_base_url" {
  type = string
  default = "http://tcc-collector.servidor.marcos-travasso.dev.br"
}
