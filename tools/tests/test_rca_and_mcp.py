from conftest import REPO, alert

from platform_tools import evals
from platform_tools.mcp_server import PlatformTools
from platform_tools.rca import CATEGORIES, Evidence, LLMClassifier, RuleClassifier, analyze


def test_rule_classifier_on_live_evidence(cluster):
    assert analyze(alert("HighErrorRate", "orders"), cluster).category == "bad_deploy"
    assert analyze(alert("PodCrashLooping", "cart", key="deployment"), cluster).category == "out_of_memory"


def test_eval_suite_baseline():
    report = evals.run(RuleClassifier(), evals.load_cases(REPO / "evals/rca_cases.yaml"))
    assert report.total == 20
    assert report.accuracy >= 0.8  # regression gate for the rule baseline
    print(report.render())


def test_llm_classifier_rejects_out_of_list_answers(monkeypatch):
    import httpx

    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": '{"category": "cosmic_rays", "summary": "?"}'}}]}

    monkeypatch.setattr(httpx, "post", lambda *a, **k: Resp())
    result = LLMClassifier(base_url="http://llm", model="m").classify(Evidence("A", "n", "w", "", [], ""))
    assert result.category == "unknown"
    assert "unknown" in CATEGORIES


def test_mcp_tools_are_read_only(cluster, policy):
    tools = PlatformTools(cluster, policy)  # policy.dry_run is False here
    assert tools.workload_status("shop", "orders")["kind"] == "Rollout"
    assert "Rollout updated" in tools.recent_events("shop", "orders")[0]
    assert "KeyError" in tools.pod_logs("shop", "orders")
    assert tools.root_cause("HighErrorRate", "shop", "orders")["category"] == "bad_deploy"
    proposal = tools.propose_remediation("HighErrorRate", "shop", "orders")
    assert proposal["action"] == "abort_rollout" and not proposal["executed"]
    assert cluster.actions == []  # nothing was changed
    assert "error" in tools.workload_status("shop", "missing")


def test_mcp_server_registers_tools(cluster, policy):
    import asyncio

    from platform_tools.mcp_server import build_server

    server = build_server(PlatformTools(cluster, policy))
    names = {t.name for t in asyncio.run(server.list_tools())}
    assert names == {"workload_status", "recent_events", "pod_logs", "root_cause", "propose_remediation"}
