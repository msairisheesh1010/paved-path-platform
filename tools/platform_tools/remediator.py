"""Self-healing remediator: turns Alertmanager alerts into safe, audited actions.

Alertmanager posts firing alerts to /alerts. Each alert is matched to a runbook
entry (runbooks.yaml) that names an action: restart, scale_up, abort_rollout or
notify. Before anything touches the cluster, a chain of guards runs:

  1. allowlist  - only namespaces opted in to automation
  2. dry run    - decisions are logged but not executed
  3. cooldown   - the same action on the same workload at most once per window
  4. budget     - a global cap on actions per hour; beyond it we escalate to a human
  5. bounds     - scale_up never exceeds the runbook's max_replicas

Every decision, executed or not, is written to an append-only JSON-lines audit log
and carries an RCA summary so the on-call engineer sees why it happened.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .cluster import Cluster
from .rca import analyze


@dataclass
class RunbookEntry:
    action: str  # restart | scale_up | abort_rollout | notify
    step: int = 1
    max_replicas: int = 10


@dataclass
class Policy:
    dry_run: bool = True
    allowed_namespaces: set[str] = field(default_factory=set)
    cooldown_seconds: int = 600
    max_actions_per_hour: int = 6
    runbooks: dict[str, RunbookEntry] = field(default_factory=dict)

    @classmethod
    def load(cls, path: str | Path) -> Policy:
        data = yaml.safe_load(Path(path).read_text())
        return cls(
            dry_run=data.get("dryRun", True),
            allowed_namespaces=set(data.get("allowedNamespaces", [])),
            cooldown_seconds=data.get("cooldownSeconds", 600),
            max_actions_per_hour=data.get("maxActionsPerHour", 6),
            runbooks={name: RunbookEntry(**entry) for name, entry in data.get("runbooks", {}).items()},
        )


@dataclass
class Decision:
    alert: str
    namespace: str
    workload: str
    action: str
    executed: bool
    reason: str
    rca_category: str = ""
    rca_summary: str = ""
    at: float = 0.0


class Remediator:
    def __init__(
        self,
        cluster: Cluster,
        policy: Policy,
        audit_path: str | Path | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.cluster = cluster
        self.policy = policy
        self.audit_path = Path(audit_path) if audit_path else None
        self.clock = clock
        self._last_action: dict[tuple[str, str, str], float] = {}
        self._history: list[float] = []

    def handle(self, alert: dict[str, Any]) -> Decision:
        labels = alert.get("labels", {})
        name = labels.get("alertname", "unknown")
        ns = labels.get("namespace", "")
        workload = labels.get("rollout") or labels.get("deployment") or labels.get("service", "")
        workload = workload.removesuffix("-canary")  # canary Service maps to the same Rollout
        decision = self._decide(alert, name, ns, workload)
        self._audit(decision)
        return decision

    def _decide(self, alert: dict[str, Any], name: str, ns: str, workload: str) -> Decision:
        now = self.clock()

        def result(action: str, executed: bool, reason: str, rca=None) -> Decision:
            return Decision(
                name,
                ns,
                workload,
                action,
                executed,
                reason,
                rca.category if rca else "",
                rca.summary if rca else "",
                now,
            )

        if alert.get("status") == "resolved":
            return result("none", False, "alert resolved")
        entry = self.policy.runbooks.get(name)
        if entry is None:
            return result("none", False, "no runbook for this alert")
        if ns not in self.policy.allowed_namespaces:
            return result(entry.action, False, f"namespace '{ns}' is not opted in to automation")
        workload_info = self.cluster.get_workload(ns, workload)
        if workload_info is None:
            return result(entry.action, False, f"workload '{workload}' not found")

        rca = analyze(alert, self.cluster)
        if entry.action == "notify":
            return result("notify", False, "runbook asks for a human", rca)

        key = (entry.action, ns, workload)
        last = self._last_action.get(key)
        if last is not None and now - last < self.policy.cooldown_seconds:
            return result(entry.action, False, f"cooldown: last {entry.action} {int(now - last)}s ago", rca)
        self._history = [t for t in self._history if now - t < 3600]
        if len(self._history) >= self.policy.max_actions_per_hour:
            return result(entry.action, False, "hourly action budget exhausted; escalating to on-call", rca)

        if entry.action == "scale_up":
            target = workload_info.replicas + entry.step
            if target > entry.max_replicas:
                return result("scale_up", False, f"already at max_replicas={entry.max_replicas}", rca)
        if entry.action == "abort_rollout" and workload_info.kind != "Rollout":
            return result("abort_rollout", False, "workload is not an Argo Rollout", rca)

        if self.policy.dry_run:
            return result(entry.action, False, "dry run: would execute", rca)

        if entry.action == "restart":
            self.cluster.restart(ns, workload)
        elif entry.action == "scale_up":
            self.cluster.scale(ns, workload, workload_info.replicas + entry.step)
        elif entry.action == "abort_rollout":
            self.cluster.abort_rollout(ns, workload)
        self._last_action[key] = now
        self._history.append(now)
        return result(entry.action, True, "executed", rca)

    def _audit(self, d: Decision) -> None:
        if self.audit_path:
            with self.audit_path.open("a") as f:
                f.write(json.dumps(asdict(d)) + "\n")


def create_app(remediator: Remediator):
    """FastAPI app exposing the Alertmanager webhook receiver."""
    from fastapi import FastAPI

    app = FastAPI(title="remediator")

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/alerts")
    def alerts(payload: dict[str, Any]) -> dict[str, Any]:
        decisions = [asdict(remediator.handle(a)) for a in payload.get("alerts", [])]
        return {"decisions": decisions}

    return app
