"""Exact agreement for structured answers, separate from kappa Strategies."""
from dataclasses import dataclass


@dataclass(frozen=True)
class ExactQuestionAgreement:
    def compute(self, pairs):
        return sum(first == second for first, second in pairs) / len(pairs) if len(pairs) else None
