# Development environment on GCP: VPC -> GKE -> Argo CD bootstrap.
#   tofu init && tofu apply -var project_id=my-project -var 'api_allowed_cidrs=["203.0.113.10/32"]'
terraform {
  required_version = ">= 1.6"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.12"
    }
    helm = {
      source  = "hashicorp/helm"
      version = "~> 2.16"
    }
  }
  backend "gcs" {
    bucket = "paved-path-tfstate"
    prefix = "gcp-dev"
  }
}

variable "project_id" {
  type = string
}

variable "region" {
  type    = string
  default = "us-central1"
}

variable "api_allowed_cidrs" {
  type = list(string)
}

locals {
  name = "paved-path-dev"
}

provider "google" {
  project = var.project_id
  region  = var.region
  default_labels = {
    environment = "dev"
    managed-by  = "opentofu"
  }
}

data "google_client_config" "current" {}

module "network" {
  source = "../../modules/network-gcp"
  name   = local.name
  region = var.region
}

module "cluster" {
  source              = "../../modules/cluster-gcp"
  name                = local.name
  project_id          = var.project_id
  region              = var.region
  network             = module.network.network
  subnetwork          = module.network.subnetwork
  api_allowed_cidrs   = var.api_allowed_cidrs
  deletion_protection = false # dev only
}

provider "helm" {
  kubernetes {
    host                   = module.cluster.endpoint
    token                  = data.google_client_config.current.access_token
    cluster_ca_certificate = base64decode(module.cluster.ca_certificate)
  }
}

module "platform" {
  source = "../../modules/platform-bootstrap"
}

output "kubeconfig_command" {
  value = "gcloud container clusters get-credentials ${module.cluster.cluster_name} --region ${var.region}"
}
