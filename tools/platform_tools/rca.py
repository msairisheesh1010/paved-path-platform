"""Root-cause analysis for platform alerts.

`analyze` gathers evidence about the affected workload (alert labels, recent
Kubernetes events, the tail of the pod logs, rollout state) and classifies the
incident into one of a fixed set of categories.

Two classifiers share the same evidence bundle and the same output format:

* `RuleClassifier`: deterministic signature rules. It is the default and the
  baseline that the evaluation suite measures.
* `LLMClassifier`: sends the evidence to an LLM through any OpenAI-compatible
  chat endpoint (LLM_BASE_URL / LLM_MODEL / LLM_API_KEY) and asks for a
  category from the same closed list, so its answers can be scored with the
  same evaluation cases.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import Any, Protocol

from .cluster import Cluster

CATEGORIES = [
    "bad_deploy",  # new version raises errors/latency during or after a rollout
    "out_of_memory",  # OOMKilled containers
    "image_pull",  # image missing or registry auth failure
    "config_error",  # missing secret/configmap, bad env, failed startup checks
    "dependency_failure",  # downstream database/API unreachable or timing out
    "tls_certificate",  # expired or invalid certificate, mTLS handshake failures
    "capacity",  # saturation: CPU throttling, queue backlog, too few replicas
    "unknown",
]


@dataclass
class Evidence:
    alert: str
    namespace: str
    workload: str
    rollout_phase: str
    events: list[str]
    logs: str

    def as_text(self) -> str:
        return (
            f"alert: {self.alert}\nworkload: {self.namespace}/{self.workload}\n"
            f"rollout phase: {self.rollout_phase or 'n/a'}\n"
            f"events:\n" + "\n".join(f"  - {e}" for e in self.events) + f"\nlogs:\n{self.logs}"
        )


@dataclass
class RcaResult:
    category: str
    summary: str
    signals: list[str]


class Classifier(Protocol):
    def classify(self, ev: Evidence) -> RcaResult: ...


def collect(alert: dict[str, Any], cluster: Cluster | None) -> Evidence:
    labels = alert.get("labels", {})
    ns = labels.get("namespace", "")
    workload = labels.get("rollout") or labels.get("deployment") or labels.get("service", "")
    workload = workload.removesuffix("-canary")  # canary Service maps to the same Rollout
    phase, events, logs = "", [], ""
    if cluster is not None:
        w = cluster.get_workload(ns, workload)
        phase = w.rollout_phase if w else ""
        events = [f"{e.reason}: {e.message}" for e in cluster.events(ns, workload)]
        logs = cluster.pod_logs(ns, workload, tail=60)
    return Evidence(labels.get("alertname", ""), ns, workload, phase, events, logs)


# Ordered: the first matching rule wins, so the most specific signatures come first.
_RULES: list[tuple[str, list[str]]] = [
    ("out_of_memory", [r"OOMKilled", r"out of memory", r"Memory cgroup out of memory"]),
    ("image_pull", [r"ImagePullBackOff", r"ErrImagePull", r"manifest unknown", r"pull access denied"]),
    ("tls_certificate", [r"x509", r"certificate has expired", r"tls: bad certificate", r"handshake fail"]),
    (
        "config_error",
        [
            r"secret \S+ not found",
            r"configmap \S+ not found",
            r"CreateContainerConfigError",
            r"missing required (env|configuration)",
            r"invalid configuration",
        ],
    ),
    (
        "dependency_failure",
        [
            r"connection refused",
            r"timed out connecting",
            r"ECONNREFUSED",
            r"upstream connect error",
            r"could not connect to (server|database)",
        ],
    ),
    ("capacity", [r"CPUThrottling", r"queue (is )?full", r"too many requests", r"FailedScheduling.*Insufficient"]),
]


class RuleClassifier:
    def classify(self, ev: Evidence) -> RcaResult:
        haystack = "\n".join(ev.events) + "\n" + ev.logs
        for category, patterns in _RULES:
            hits = [p for p in patterns if re.search(p, haystack, re.IGNORECASE)]
            if hits:
                return RcaResult(category, f"{category}: matched {', '.join(hits)}", hits)
        # No log/event signature: an error-rate alert during a progressing rollout points at the new version.
        rolling = ev.rollout_phase in ("Progressing", "Paused", "Degraded")
        if rolling and re.search(r"error|latency|5xx", ev.alert, re.I):
            return RcaResult("bad_deploy", "error-rate alert while a rollout is in progress", ["rollout_phase"])
        if re.search(r"latency|saturation|cpu", ev.alert, re.I):
            return RcaResult("capacity", "latency/saturation alert without failure signatures", ["alertname"])
        return RcaResult("unknown", "no known signature in events or logs", [])


class LLMClassifier:
    """Classifies through an OpenAI-compatible chat completions endpoint."""

    def __init__(self, base_url: str | None = None, model: str | None = None, api_key: str | None = None):
        self.base_url = (base_url or os.environ["LLM_BASE_URL"]).rstrip("/")
        self.model = model or os.environ.get("LLM_MODEL", "gpt-4o-mini")
        self.api_key = api_key or os.environ.get("LLM_API_KEY", "")

    def classify(self, ev: Evidence) -> RcaResult:
        import httpx

        prompt = (
            "You are an SRE assistant. Classify the root cause of this Kubernetes incident.\n"
            f'Answer with JSON: {{"category": one of {CATEGORIES}, "summary": one sentence, '
            '"signals": list of the evidence lines you relied on}.\n\n' + ev.as_text()
        )
        resp = httpx.post(
            f"{self.base_url}/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={
                "model": self.model,
                "temperature": 0,
                "response_format": {"type": "json_object"},
                "messages": [{"role": "user", "content": prompt}],
            },
            timeout=60,
        )
        resp.raise_for_status()
        data = json.loads(resp.json()["choices"][0]["message"]["content"])
        category = data.get("category", "unknown")
        if category not in CATEGORIES:  # never trust free-form output
            category = "unknown"
        return RcaResult(category, data.get("summary", ""), data.get("signals", []))


def default_classifier() -> Classifier:
    return LLMClassifier() if os.environ.get("LLM_BASE_URL") else RuleClassifier()


def analyze(alert: dict[str, Any], cluster: Cluster | None, classifier: Classifier | None = None) -> RcaResult:
    return (classifier or default_classifier()).classify(collect(alert, cluster))
