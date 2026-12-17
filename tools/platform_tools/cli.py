"""`pave`: the developer-facing CLI of the platform.

pave new-service NAME --team T --image REPO:TAG [--port N]
pave check                 validate all service definitions (run in CI)
pave eval-rca [--llm]      score the RCA classifier on evals/rca_cases.yaml
pave serve-remediator      run the Alertmanager webhook receiver
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import scaffold


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="pave")
    p.add_argument("--root", default=".", help="repository root")
    sub = p.add_subparsers(dest="cmd", required=True)

    n = sub.add_parser("new-service", help="scaffold a service on the golden path")
    n.add_argument("name")
    n.add_argument("--team", required=True)
    n.add_argument("--image", required=True)
    n.add_argument("--port", type=int, default=8080)

    sub.add_parser("check", help="validate services/*/values.yaml")

    e = sub.add_parser("eval-rca", help="evaluate the RCA classifier")
    e.add_argument("--cases", default="evals/rca_cases.yaml")
    e.add_argument("--llm", action="store_true", help="evaluate the LLM classifier (needs LLM_BASE_URL)")
    e.add_argument("--min-accuracy", type=float, default=0.0, help="fail if accuracy is below this")

    s = sub.add_parser("serve-remediator", help="run the Alertmanager webhook receiver")
    default_policy = os.environ.get("REMEDIATOR_POLICY", "gitops/platform-config/remediator-policy.yaml")
    s.add_argument("--policy", default=default_policy)
    s.add_argument("--port", type=int, default=8080)

    args = p.parse_args(argv)
    root = Path(args.root)

    if args.cmd == "new-service":
        try:
            path = scaffold.new_service(root, args.name, args.team, args.image, args.port)
        except scaffold.ScaffoldError as err:
            print(f"error: {err}", file=sys.stderr)
            return 1
        print(f"created {path}\nopen a pull request; Argo CD deploys it after merge")
        return 0

    if args.cmd == "check":
        errors = scaffold.check(root)
        for err in errors:
            print(f"error: {err}", file=sys.stderr)
        count = len(list((root / "services").glob("*/values.yaml")))
        print(f"{count} service(s) checked, {len(errors)} error(s)")
        return 1 if errors else 0

    if args.cmd == "eval-rca":
        from . import evals
        from .rca import LLMClassifier, RuleClassifier

        classifier = LLMClassifier() if args.llm else RuleClassifier()
        report = evals.run(classifier, evals.load_cases(root / args.cases))
        print(f"classifier: {type(classifier).__name__}")
        print(report.render())
        return 1 if report.accuracy < args.min_accuracy else 0

    if args.cmd == "serve-remediator":
        import uvicorn

        from .cluster import KubeCluster
        from .remediator import Policy, Remediator, create_app

        policy = Policy.load(args.policy)
        app = create_app(Remediator(KubeCluster(), policy, audit_path=os.environ.get("AUDIT_LOG", "audit.jsonl")))
        uvicorn.run(app, host="0.0.0.0", port=args.port)
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
