output "network" {
  value = google_compute_network.this.self_link
}

output "subnetwork" {
  value = google_compute_subnetwork.nodes.self_link
}
