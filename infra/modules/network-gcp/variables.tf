variable "name" {
  type = string
}

variable "region" {
  type = string
}

variable "node_cidr" {
  type    = string
  default = "10.50.0.0/20"
}

variable "pod_cidr" {
  type    = string
  default = "10.52.0.0/14"
}

variable "service_cidr" {
  type    = string
  default = "10.56.0.0/20"
}
