# EKS cluster with a managed node group. IRSA is on so platform components
# get scoped IAM roles instead of node-wide credentials; the API endpoint is
# limited to the CIDRs operators connect from.
module "eks" {
  source  = "terraform-aws-modules/eks/aws"
  version = "~> 20.31"

  cluster_name    = var.name
  cluster_version = var.kubernetes_version

  vpc_id     = var.vpc_id
  subnet_ids = var.subnet_ids

  cluster_endpoint_public_access       = true
  cluster_endpoint_public_access_cidrs = var.api_allowed_cidrs
  enable_irsa                          = true

  enable_cluster_creator_admin_permissions = true

  cluster_addons = {
    coredns                = {}
    kube-proxy             = {}
    vpc-cni                = {}
    eks-pod-identity-agent = {}
  }

  eks_managed_node_groups = {
    general = {
      instance_types = var.instance_types
      min_size       = var.min_nodes
      max_size       = var.max_nodes
      desired_size   = var.min_nodes
      capacity_type  = "ON_DEMAND"
    }
  }

  tags = var.tags
}
