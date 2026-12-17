"""MCP server that lets an AI assistant investigate the platform safely.

Exposes read-only investigation tools (workload status, events, logs, RCA) and
one write-shaped tool, `propose_remediation`, which only ever returns the
decision the remediator *would* take: it runs the policy in dry-run mode, so
an agent can never mutate the cluster through this server.

Run against the current kube context:  python -m platform_tools.mcp_server
Or point an MCP client (Claude Desktop, an agent framework) at that command.
"""

from __future__ import annotations

import os
from dataclasses import asdict, replace
from typing import Any

from .cluster import Cluster
from .rca import analyze
from .remediator import Policy, Remediator


class PlatformTools:
    """Plain functions behind the MCP tools, kept separate so they are unit-testable."""

    def __init__(self, cluster: Cluster, policy: Policy):
        self.cluster = cluster
        # Force dry run: proposals must never execute.
        self.remediator = Remediator(cluster, replace(policy, dry_run=True))

    def workload_status(self, namespace: str, name: str) -> dict[str, Any]:
        w = self.cluster.get_workload(namespace, name)
        return asdict(w) if w else {"error": f"{namespace}/{name} not found"}

    def recent_events(self, namespace: str, name: str) -> list[str]:
        return [f"{e.reason}: {e.message} (x{e.count})" for e in self.cluster.events(namespace, name)]

    def pod_logs(self, namespace: str, name: str, tail: int = 50) -> str:
        return self.cluster.pod_logs(namespace, name, tail=min(tail, 500))

    def root_cause(self, alertname: str, namespace: str, name: str) -> dict[str, Any]:
        alert = {"labels": {"alertname": alertname, "namespace": namespace, "rollout": name}}
        return asdict(analyze(alert, self.cluster))

    def propose_remediation(self, alertname: str, namespace: str, name: str) -> dict[str, Any]:
        alert = {"status": "firing", "labels": {"alertname": alertname, "namespace": namespace, "rollout": name}}
        return asdict(self.remediator.handle(alert))


def build_server(tools: PlatformTools):
    from mcp.server.mcpserver import MCPServer  # MCP Python SDK 2.x

    mcp = MCPServer("platform")

    @mcp.tool()
    def workload_status(namespace: str, name: str) -> dict:
        """Replicas, readiness, image and Argo Rollout phase of a workload."""
        return tools.workload_status(namespace, name)

    @mcp.tool()
    def recent_events(namespace: str, name: str) -> list[str]:
        """Recent Kubernetes events for a workload's objects."""
        return tools.recent_events(namespace, name)

    @mcp.tool()
    def pod_logs(namespace: str, name: str, tail: int = 50) -> str:
        """Tail of the logs from up to three pods of a workload."""
        return tools.pod_logs(namespace, name, tail)

    @mcp.tool()
    def root_cause(alertname: str, namespace: str, name: str) -> dict:
        """Classify the likely root cause of an alert from events, logs and rollout state."""
        return tools.root_cause(alertname, namespace, name)

    @mcp.tool()
    def propose_remediation(alertname: str, namespace: str, name: str) -> dict:
        """What the remediator would do for this alert (always dry run; never changes the cluster)."""
        return tools.propose_remediation(alertname, namespace, name)

    return mcp


def main() -> None:
    from .cluster import KubeCluster

    policy = Policy.load(os.environ.get("REMEDIATOR_POLICY", "gitops/platform-config/remediator-policy.yaml"))
    build_server(PlatformTools(KubeCluster(), policy)).run()


if __name__ == "__main__":
    main()
