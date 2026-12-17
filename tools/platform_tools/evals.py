"""Evaluation harness for the RCA classifiers.

Runs a classifier over the labelled cases in evals/rca_cases.yaml and reports
accuracy, per-category recall and every miss, so a change to the rules or the
LLM prompt can be compared against a fixed baseline before it ships.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import yaml

from .rca import CATEGORIES, Classifier, Evidence


@dataclass
class EvalReport:
    total: int
    correct: int
    per_category: dict[str, tuple[int, int]]  # category -> (correct, total)
    misses: list[tuple[str, str, str]]  # (case id, expected, got)

    @property
    def accuracy(self) -> float:
        return self.correct / self.total if self.total else 0.0

    def render(self) -> str:
        lines = [f"accuracy: {self.correct}/{self.total} = {self.accuracy:.0%}", "per-category recall:"]
        for cat in CATEGORIES:
            if cat in self.per_category:
                ok, n = self.per_category[cat]
                lines.append(f"  {cat:<20} {ok}/{n}")
        if self.misses:
            lines.append("misses:")
            lines += [f"  {cid}: expected {exp}, got {got}" for cid, exp, got in self.misses]
        return "\n".join(lines)


def load_cases(path: str | Path) -> list[dict]:
    return yaml.safe_load(Path(path).read_text())["cases"]


def run(classifier: Classifier, cases: list[dict]) -> EvalReport:
    totals: Counter[str] = Counter()
    hits: Counter[str] = Counter()
    misses = []
    for case in cases:
        ev = Evidence(
            case["alert"],
            "default",
            case["id"],
            case.get("rollout_phase", ""),
            case.get("events", []),
            case.get("logs", ""),
        )
        got = classifier.classify(ev).category
        totals[case["expected"]] += 1
        if got == case["expected"]:
            hits[case["expected"]] += 1
        else:
            misses.append((case["id"], case["expected"], got))
    return EvalReport(len(cases), sum(hits.values()), {c: (hits[c], totals[c]) for c in totals}, misses)
