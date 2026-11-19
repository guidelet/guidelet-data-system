"""Pure J11 transformation and sequential named filter steps (no DB/file I/O)."""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from app.scoring.template_regions import template_candidates
from app.warehouse.doubled_newlines import inspect_doubled_lf, preview_doubled_lf
from app.warehouse.judge_export.models import (
    ALLOWED_BULK_LANGUAGES,
    MAX_NON_EMPTY_LINES,
    FilterDecision,
    FlagSourceError,
    ProblemFlags,
    RejectedRow,
    TemplateCandidateItem,
    WorkingSubmission,
)
from app.warehouse.judge_export.ports import FilterStep


def compute_code_hash(code: str) -> str:
    """Compute canonical code hash: ``"sha256:" + sha256(code.replace("\\r\\n", "\\n").encode("utf-8")).hexdigest()``.

    Args:
        code: Source code string (already after ``doubled-lf-v1`` repair when applicable).

    Returns:
        Prefixed lowercase hex SHA-256 digest ``sha256:<64-hex>``.
    """
    normalized = code.replace("\r\n", "\n")
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
    return f"sha256:{digest}"


def count_non_empty_lines(code: str) -> int:
    """Count lines with non-whitespace content in `code`."""
    return sum(1 for line in code.splitlines() if line.strip())


def apply_doubled_lf(
    code: str, *, has_journal: bool
) -> tuple[str, bool, bool]:
    """Apply `doubled-lf-v1` once to unjournaled submissions without re-applying.

    Journaled submissions already had their DB `submission.code` repaired during
    migration or ingest, so neither repair nor partial-doubled exclusion is run
    a second time.

    Args:
        code: Raw or already-normalized DB submission code.
        has_journal: True if `(submission.id, "doubled-lf-v1")` exists in journal.

    Returns:
        Tuple `(resulting_code, was_repaired, selection_excluded)`.
    """
    if has_journal:
        return code, False, False
    inspection = inspect_doubled_lf(code)
    if inspection.selection_excluded:
        return code, False, True
    if inspection.repairable:
        return preview_doubled_lf(code), True, False
    return code, False, False


def extract_template_candidates(
    code: str, language: str
) -> list[TemplateCandidateItem]:
    """Compute schema-compliant `{start, end, reason}` candidates on exported code."""
    raw = template_candidates(code, language)
    return [
        TemplateCandidateItem(
            start=row["start"], end=row["end"], reason=row["reason"]
        )
        for row in raw
    ]


class DoubledLfFilter:
    """Step 1 (J11.1): exclude 80-99% doubled-LF and repair unjournaled repairable code."""

    name = "step_1_doubled_lf_v1"

    def __init__(self) -> None:
        self.repaired_count = 0
        self.already_journaled_count = 0

    def evaluate(self, item: WorkingSubmission) -> FilterDecision:
        """Apply doubled-LF policy and update `item.code` and `item.code_hash` if kept."""
        if item.record.has_doubled_lf_journal:
            self.already_journaled_count += 1
        code, repaired, excluded = apply_doubled_lf(
            item.code, has_journal=item.record.has_doubled_lf_journal
        )
        if excluded:
            return FilterDecision(keep=False, reason="doubled_lf_selection_excluded")
        if repaired:
            self.repaired_count += 1
        item.code = code
        item.repaired_doubled_lf = repaired
        item.code_hash = compute_code_hash(code)
        return FilterDecision(keep=True)


class ProblemFlagsFilter:
    """Step 2 (J11.2): drop interactive, file-I/O, and generated-checker problems."""

    name = "step_2_problem_flags"

    def __init__(self, flags_by_problem: dict[str, ProblemFlags]) -> None:
        self._flags = flags_by_problem

    def evaluate(self, item: WorkingSubmission) -> FilterDecision:
        """Reject submission when its problem carries any step-2 exclusion flag."""
        flags = self._flags.get(item.record.problem_id)
        if flags is None:
            raise FlagSourceError(
                f"Missing resolved flags for problem {item.record.problem_id!r}"
            )
        if flags.interactive:
            return FilterDecision(keep=False, reason="interactive_problem")
        if flags.file_io:
            return FilterDecision(keep=False, reason="file_io_problem")
        if flags.generated_checker:
            return FilterDecision(keep=False, reason="generated_checker_problem")
        return FilterDecision(keep=True)


class LanguageFilter:
    """Step 3 (J11.3): retain only CPP, JAVA, and PYTHON (excludes C)."""

    name = "step_3_language"

    def __init__(
        self, allowed_languages: frozenset[str] = ALLOWED_BULK_LANGUAGES
    ) -> None:
        self._allowed = allowed_languages

    def evaluate(self, item: WorkingSubmission) -> FilterDecision:
        """Reject submissions whose language is outside `{CPP, JAVA, PYTHON}`."""
        if item.record.language not in self._allowed:
            return FilterDecision(
                keep=False,
                reason=f"unsupported_language:{item.record.language}",
            )
        return FilterDecision(keep=True)


class NonEmptyLineLimitFilter:
    """Step 4 (J11.4): reject submissions exceeding 400 non-empty lines."""

    name = "step_4_non_empty_lines"

    def __init__(self, max_lines: int = MAX_NON_EMPTY_LINES) -> None:
        self._max_lines = max_lines

    def evaluate(self, item: WorkingSubmission) -> FilterDecision:
        """Count non-whitespace lines on the LF-repaired code and enforce `<= max_lines`."""
        if count_non_empty_lines(item.code) > self._max_lines:
            return FilterDecision(
                keep=False,
                reason=f"exceeds_{self._max_lines}_non_empty_lines",
            )
        return FilterDecision(keep=True)


class CodeHashDedupFilter:
    """Step 5 (J11.5): deduplicate by `code_hash`, keeping smallest `(source, id)`."""

    name = "step_5_code_hash_dedup"

    def __init__(self) -> None:
        self._seen: dict[str, tuple[str, str]] = {}

    def evaluate(self, item: WorkingSubmission) -> FilterDecision:
        """Keep first seen natural key per `code_hash` in sorted stream order."""
        key = (item.record.source, item.record.source_submission_id)
        existing = self._seen.get(item.code_hash)
        if existing is not None:
            return FilterDecision(
                keep=False,
                reason="duplicate_code_hash",
                kept_natural_key=existing,
            )
        self._seen[item.code_hash] = key
        return FilterDecision(keep=True)


class EvalSetExclusionFilter:
    """Step 6 (J11.6): exclude any submission belonging to GOLD or CAL* eval sets."""

    name = "step_6_eval_set_exclusion"

    def evaluate(self, item: WorkingSubmission) -> FilterDecision:
        """Reject submissions present in any `GOLD` or `CAL*` evaluation set."""
        if any(
            role == "GOLD" or role.startswith("CAL")
            for role in item.record.eval_set_roles
        ):
            return FilterDecision(keep=False, reason="in_gold_or_cal_eval_set")
        return FilterDecision(keep=True)


@dataclass
class StepMetrics:
    """Per-step before/after and rejection-reason counters for the manifest."""

    step: str
    input_count: int = 0
    output_count: int = 0
    rejected_count: int = 0
    rejected_by_reason: Counter[str] = field(default_factory=Counter)

    def to_dict(self) -> dict[str, Any]:
        """Serialize step counters deterministically for JSON output."""
        return {
            "step": self.step,
            "input": self.input_count,
            "output": self.output_count,
            "rejected": self.rejected_count,
            "rejected_by_reason": dict(sorted(self.rejected_by_reason.items())),
        }


class FilterPipeline:
    """Evaluate a fixed sequence of `FilterStep` instances and record metrics."""

    def __init__(self, steps: Sequence[FilterStep]) -> None:
        self.steps = list(steps)
        self.metrics = [StepMetrics(step=step.name) for step in self.steps]

    def process(self, item: WorkingSubmission) -> tuple[bool, RejectedRow | None]:
        """Run `item` through all steps, stopping on the first rejection."""
        for step, stat in zip(self.steps, self.metrics, strict=True):
            stat.input_count += 1
            decision = step.evaluate(item)
            if not decision.keep:
                reason = decision.reason or "rejected"
                stat.rejected_count += 1
                stat.rejected_by_reason[reason] += 1
                return False, RejectedRow(
                    source=item.record.source,
                    source_submission_id=item.record.source_submission_id,
                    problem_id=item.record.problem_id,
                    step=step.name,
                    reason=reason,
                    kept_natural_key=decision.kept_natural_key,
                )
            stat.output_count += 1
        return True, None
