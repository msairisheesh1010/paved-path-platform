import json

from conftest import alert

from platform_tools.remediator import Remediator, create_app


class Clock:
    def __init__(self):
        self.t = 1_000.0

    def __call__(self):
        return self.t


def test_bad_canary_is_aborted_with_rca(cluster, policy):
    d = Remediator(cluster, policy).handle(alert("HighErrorRate", "orders"))
    assert d.executed and d.action == "abort_rollout"
    assert d.rca_category == "bad_deploy"
    assert cluster.actions == [("abort_rollout", "shop", "orders")]


def test_canary_service_label_maps_to_rollout(cluster, policy):
    d = Remediator(cluster, policy).handle(alert("HighErrorRate", "orders-canary", key="service"))
    assert d.executed and d.workload == "orders"


def test_dry_run_never_touches_cluster(cluster, policy):
    policy.dry_run = True
    d = Remediator(cluster, policy).handle(alert("PodCrashLooping", "cart", key="deployment"))
    assert not d.executed and "dry run" in d.reason
    assert cluster.actions == []


def test_namespace_allowlist(cluster, policy):
    d = Remediator(cluster, policy).handle(alert("PodCrashLooping", "cart", namespace="payments", key="deployment"))
    assert not d.executed and "not opted in" in d.reason


def test_cooldown_blocks_repeat_then_expires(cluster, policy):
    clock = Clock()
    r = Remediator(cluster, policy, clock=clock)
    assert r.handle(alert("PodCrashLooping", "cart", key="deployment")).executed
    clock.t += 60
    second = r.handle(alert("PodCrashLooping", "cart", key="deployment"))
    assert not second.executed and "cooldown" in second.reason
    clock.t += 600
    assert r.handle(alert("PodCrashLooping", "cart", key="deployment")).executed


def test_hourly_budget_escalates(cluster, policy):
    clock = Clock()
    policy.cooldown_seconds = 0
    r = Remediator(cluster, policy, clock=clock)
    results = []
    for _ in range(5):
        clock.t += 1
        results.append(r.handle(alert("PodCrashLooping", "cart", key="deployment")))
    assert [d.executed for d in results] == [True, True, True, False, False]
    assert "escalating" in results[-1].reason


def test_scale_up_respects_max_replicas(cluster, policy):
    policy.cooldown_seconds = 0
    r = Remediator(cluster, policy)
    assert r.handle(alert("HighCPUSaturation", "orders")).executed  # 3 -> 5
    assert cluster.get_workload("shop", "orders").replicas == 5
    blocked = r.handle(alert("HighCPUSaturation", "orders"))  # 5 -> 7 > 6
    assert not blocked.executed and "max_replicas" in blocked.reason


def test_abort_requires_rollout(cluster, policy):
    d = Remediator(cluster, policy).handle(alert("HighErrorRate", "cart", key="deployment"))
    assert not d.executed and "not an Argo Rollout" in d.reason


def test_notify_and_unknown_and_resolved(cluster, policy):
    r = Remediator(cluster, policy)
    assert r.handle(alert("TargetDown", "orders")).action == "notify"
    assert r.handle(alert("SomethingElse", "orders")).reason == "no runbook for this alert"
    assert r.handle(alert("HighErrorRate", "orders", status="resolved")).reason == "alert resolved"
    assert cluster.actions == []


def test_audit_log_records_every_decision(cluster, policy, tmp_path):
    log = tmp_path / "audit.jsonl"
    r = Remediator(cluster, policy, audit_path=log)
    r.handle(alert("HighErrorRate", "orders"))
    r.handle(alert("SomethingElse", "orders"))
    rows = [json.loads(line) for line in log.read_text().splitlines()]
    assert [row["executed"] for row in rows] == [True, False]


def test_webhook_endpoint(cluster, policy):
    from fastapi.testclient import TestClient

    client = TestClient(create_app(Remediator(cluster, policy)))
    assert client.get("/healthz").json() == {"status": "ok"}
    resp = client.post("/alerts", json={"alerts": [alert("HighErrorRate", "orders")]})
    assert resp.json()["decisions"][0]["action"] == "abort_rollout"


def test_policy_file_in_repo_loads():
    from conftest import REPO

    from platform_tools.remediator import Policy

    p = Policy.load(REPO / "gitops/platform-config/remediator-policy.yaml")
    assert p.dry_run is True  # ships in dry run
    assert p.runbooks["HighErrorRate"].action == "abort_rollout"
