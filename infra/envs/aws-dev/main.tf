# Development environment on AWS: VPC -> EKS -> Argo CD bootstrap.
#   tofu init && tofu apply -var 'api_allowed_cidrs=["203.0.113.10/32"]'
terraform {
  required_version = ">= 1.6"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.80"
    }
    helm = {
      source  = "hashicorp/helm"
      version = "~> 2.16"
    }
  }
  # Remote state with locking; bucket and table are created once per account.
  backend "s3" {
    bucket         = "paved-path-tfstate"
    key            = "aws-dev/terraform.tfstate"
    region         = "us-west-2"
    dynamodb_table = "paved-path-tflock"
    encrypt        = true
  }
}

variable "region" {
  type    = string
  default = "us-west-2"
}

variable "api_allowed_cidrs" {
  type = list(string)
}

locals {
  name = "paved-path-dev"
  tags = { environment = "dev", managed-by = "opentofu", project = "paved-path-platform" }
}

provider "aws" {
  region = var.region
  default_tags {
    tags = local.tags
  }
}

module "network" {
  source = "../../modules/network-aws"
  name   = local.name
  azs    = ["${var.region}a", "${var.region}b", "${var.region}c"]
  tags   = local.tags
}

module "cluster" {
  source            = "../../modules/cluster-aws"
  name              = local.name
  vpc_id            = module.network.vpc_id
  subnet_ids        = module.network.private_subnet_ids
  api_allowed_cidrs = var.api_allowed_cidrs
  tags              = local.tags
}

provider "helm" {
  kubernetes {
    host                   = module.cluster.endpoint
    cluster_ca_certificate = base64decode(module.cluster.ca_certificate)
    exec {
      api_version = "client.authentication.k8s.io/v1beta1"
      command     = "aws"
      args        = ["eks", "get-token", "--cluster-name", module.cluster.cluster_name, "--region", var.region]
    }
  }
}

module "platform" {
  source = "../../modules/platform-bootstrap"
}

output "kubeconfig_command" {
  value = "aws eks update-kubeconfig --name ${module.cluster.cluster_name} --region ${var.region}"
}
