variable "aws_region" {
  type        = string
  description = "Região AWS"
  default     = "us-east-1"
}

variable "instance_type" {
  type        = string
  description = "Tipo da instância"
  default     = "t2.medium"
}

variable "root_volume_size" {
  type        = number
  description = "Tamanho do disco root em GB"
  default     = 20
}

variable "instance_name" {
  type        = string
  description = "Nome da instância"
  default     = "ec2-ami-builder-tcc"
}

variable "key_name" {
  type        = string
  description = "Nome do KeyPair existente na AWS"
  default     = "tcc-key-p"
}

variable "my_ip_cidr" {
  type        = string
  description = "Seu IP público em formato CIDR (ex: 200.200.200.200/32)"
  default     = "191.219.215.159/32"
}


variable "project_name" {
  type        = string
  description = "Nome do projeto (usado em tags e nomes)"
  default     = "tcc"
}

variable "existing_iam_role_name" {
  type        = string
  description = "Nome da IAM Role já existente para anexar na EC2"
  default     = "tcc-ec2-full"
}
