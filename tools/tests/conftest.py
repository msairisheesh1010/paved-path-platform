import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from platform_tools.cluster import Event, FakeCluster, Workload  # noqa: E402
from platform_tools.remediator import Policy, RunbookEntry  # noqa: E402

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def no_llm(monkeypatch):
    monkeypatch.delenv("LLM_BASE_URL", raising=False)


@pytest.fixture
def cluster():
    c = FakeCluster()
    c.add(
        Workload("shop", "orders", "Rollout", replicas=3, ready=3, image="orders:2.0", rollout_phase="Progressing"),
        logs="ERROR KeyError: 'currency_code'",
        events=[Event("RolloutUpdated", "Rollout updated to revision 7", "orders")],
    )
    c.add(
        Workload("shop", "cart", "Deployment", replicas=2, ready=1, image="cart:1.4"),
        events=[Event("Killing", "Container cart was OOMKilled", "cart-7d9f")],
    )
    return c


@pytest.fixture
def policy():
    return Policy(
        dry_run=False,
        allowed_namespaces={"shop"},
        cooldown_seconds=600,
        max_actions_per_hour=3,
        runbooks={
            "HighErrorRate": RunbookEntry("abort_rollout"),
            "PodCrashLooping": RunbookEntry("restart"),
            "HighCPUSaturation": RunbookEntry("scale_up", step=2, max_replicas=6),
            "TargetDown": RunbookEntry("notify"),
        },
    )


def alert(name, workload, namespace="shop", status="firing", key="rollout"):
    return {"status": status, "labels": {"alertname": name, "namespace": namespace, key: workload}}
