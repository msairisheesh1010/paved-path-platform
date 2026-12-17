variable "repo_url" {
  type    = string
  default = "https://github.com/msairisheesh1010/paved-path-platform.git"
}

variable "revision" {
  type    = string
  default = "main"
}

variable "argocd_chart_version" {
  type    = string
  default = "7.7.10"
}

variable "argocd_apps_chart_version" {
  type    = string
  default = "2.0.2"
}
