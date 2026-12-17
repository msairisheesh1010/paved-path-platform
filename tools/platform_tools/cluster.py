"""Cluster access used by the remediator, the RCA engine and the MCP server.

`Cluster` is a small interface over the handful of Kubernetes operations the
platform automation needs. `KubeCluster` talks to a real cluster through the
official client; `FakeCluster` is an in-memory stand-in used by the tests and
by `pave demo`, so every decision path can be exercised without a cluster.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class Workload:
    namespace: str
    name: str
    kind: str  # "Deployment" or "Rollout"
    replicas: int
    ready: int
    image: str = ""
    rollout_phase: str = ""  # Argo Rollouts phase: Healthy, Progressing, Degraded, Paused


@dataclass
class Event:
    reason: str
    message: str
    involved: str
    count: int = 1


class Cluster(Protocol):
    def get_workload(self, namespace: str, name: str) -> Workload | None: ...
    def pod_logs(self, namespace: str, workload: str, tail: int = 50) -> str: ...
    def events(self, namespace: str, workload: str) -> list[Event]: ...
    def restart(self, namespace: str, name: str) -> None: ...
    def scale(self, namespace: str, name: str, replicas: int) -> None: ...
    def abort_rollout(self, namespace: str, name: str) -> None: ...


@dataclass
class FakeCluster:
    """In-memory cluster that records every mutating call in `actions`."""

    workloads: dict[tuple[str, str], Workload] = field(default_factory=dict)
    logs: dict[tuple[str, str], str] = field(default_factory=dict)
    event_list: dict[tuple[str, str], list[Event]] = field(default_factory=dict)
    actions: list[tuple[str, str, str]] = field(default_factory=list)

    def add(self, w: Workload, logs: str = "", events: list[Event] | None = None) -> None:
        key = (w.namespace, w.name)
        self.workloads[key] = w
        self.logs[key] = logs
        self.event_list[key] = events or []

    def get_workload(self, namespace: str, name: str) -> Workload | None:
        return self.workloads.get((namespace, name))

    def pod_logs(self, namespace: str, workload: str, tail: int = 50) -> str:
        lines = self.logs.get((namespace, workload), "").splitlines()
        return "\n".join(lines[-tail:])

    def events(self, namespace: str, workload: str) -> list[Event]:
        return list(self.event_list.get((namespace, workload), []))

    def restart(self, namespace: str, name: str) -> None:
        self.actions.append(("restart", namespace, name))

    def scale(self, namespace: str, name: str, replicas: int) -> None:
        self.actions.append(("scale", namespace, f"{name}={replicas}"))
        self.workloads[(namespace, name)].replicas = replicas

    def abort_rollout(self, namespace: str, name: str) -> None:
        self.actions.append(("abort_rollout", namespace, name))
        self.workloads[(namespace, name)].rollout_phase = "Degraded"


class KubeCluster:
    """Real implementation on top of the official Kubernetes Python client."""

    ROLLOUT = ("argoproj.io", "v1alpha1", "rollouts")

    def __init__(self) -> None:
        from kubernetes import client, config

        try:
            config.load_incluster_config()
        except config.ConfigException:
            config.load_kube_config()
        self.apps = client.AppsV1Api()
        self.core = client.CoreV1Api()
        self.custom = client.CustomObjectsApi()

    def get_workload(self, namespace: str, name: str) -> Workload | None:
        from kubernetes.client.exceptions import ApiException

        try:
            r = self.custom.get_namespaced_custom_object(*self.ROLLOUT[:2], namespace, self.ROLLOUT[2], name)
            status = r.get("status", {})
            containers = r["spec"]["template"]["spec"]["containers"]
            return Workload(
                namespace,
                name,
                "Rollout",
                r["spec"].get("replicas", 1),
                status.get("readyReplicas", 0),
                containers[0]["image"],
                status.get("phase", ""),
            )
        except ApiException as e:
            if e.status != 404:
                raise
        try:
            d = self.apps.read_namespaced_deployment(name, namespace)
        except ApiException as e:
            if e.status == 404:
                return None
            raise
        return Workload(
            namespace,
            name,
            "Deployment",
            d.spec.replicas or 0,
            d.status.ready_replicas or 0,
            d.spec.template.spec.containers[0].image,
        )

    def _pods(self, namespace: str, workload: str):
        return self.core.list_namespaced_pod(namespace, label_selector=f"app.kubernetes.io/name={workload}").items

    def pod_logs(self, namespace: str, workload: str, tail: int = 50) -> str:
        out = []
        for pod in self._pods(namespace, workload)[:3]:
            text = self.core.read_namespaced_pod_log(pod.metadata.name, namespace, tail_lines=tail)
            out.append(f"--- {pod.metadata.name}\n{text}")
        return "\n".join(out)

    def events(self, namespace: str, workload: str) -> list[Event]:
        items = self.core.list_namespaced_event(namespace).items
        return [
            Event(e.reason or "", e.message or "", e.involved_object.name, e.count or 1)
            for e in items
            if e.involved_object.name.startswith(workload)
        ][-20:]

    def restart(self, namespace: str, name: str) -> None:
        stamp = dt.datetime.now(dt.UTC).isoformat()
        patch = {"spec": {"template": {"metadata": {"annotations": {"kubectl.kubernetes.io/restartedAt": stamp}}}}}
        w = self.get_workload(namespace, name)
        if w and w.kind == "Rollout":
            self.custom.patch_namespaced_custom_object(
                *self.ROLLOUT[:2], namespace, self.ROLLOUT[2], name, {"spec": {"restartAt": stamp}}
            )
        else:
            self.apps.patch_namespaced_deployment(name, namespace, patch)

    def scale(self, namespace: str, name: str, replicas: int) -> None:
        w = self.get_workload(namespace, name)
        if w and w.kind == "Rollout":
            self.custom.patch_namespaced_custom_object(
                *self.ROLLOUT[:2], namespace, self.ROLLOUT[2], name, {"spec": {"replicas": replicas}}
            )
        else:
            self.apps.patch_namespaced_deployment_scale(name, namespace, {"spec": {"replicas": replicas}})

    def abort_rollout(self, namespace: str, name: str) -> None:
        # Same effect as `kubectl argo rollouts abort`: traffic returns to the stable version.
        self.custom.patch_namespaced_custom_object_status(
            *self.ROLLOUT[:2], namespace, self.ROLLOUT[2], name, {"status": {"abort": True}}
        )
