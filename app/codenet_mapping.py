"""Map supported CodeNet rows without repairing source data."""

import re
from dataclasses import dataclass, field
from typing import Any

from app.models.types import Language, SourcePlatform, Verdict
from app.warehouse_inputs import source_compiles

LANGUAGES = {
    "C": Language.C,
    "C++": Language.CPP,
    "Java": Language.JAVA,
    "Python": Language.PYTHON,
}
INTEGER_COLUMNS = {
    "cpu_time": "cpu_time_ms",
    "memory": "memory_kb",
    "code_size": "code_size_bytes",
}
MAX_INTEGER = 2_147_483_647


@dataclass
class SubmissionMapping:
    values: dict[str, Any] | None
    reasons: list[str] = field(default_factory=list)
    cast_failures: list[str] = field(default_factory=list)


def map_submission(
    row: dict[str, Any],
    status_map: dict[str, Verdict],
) -> SubmissionMapping:
    """Accept only rows already filtered to the four supported languages."""
    language = LANGUAGES[row["language"]]
    reasons = []
    cast_failures = [
        raw_column
        for raw_column, converted_column in INTEGER_COLUMNS.items()
        if row[raw_column] is not None
        and row[converted_column] is None
    ]

    for column in ("submission_id", "problem_id", "user_id"):
        value = row[column]
        if value is None or not value.strip():
            reasons.append(f"missing_{column}")
        elif "\x00" in value:
            reasons.append(f"nul_in_{column}")

    if row["metadata_count"] != 1:
        reasons.append("duplicate_submission_metadata")

    if row["code_count"] == 0:
        reasons.append("missing_code")
    elif row["code_count"] != 1:
        reasons.append("duplicate_code")
    elif (
        row["code"] is None
        or (
            row["decode_errors"] is not None
            and row["decode_errors"] > 0
        )
    ):
        reasons.append("decode_error")
    elif "\x00" in row["code"]:
        reasons.append("nul_in_code")

    raw_status = row["status"]
    verdict = status_map.get(raw_status)
    if verdict is None:
        reasons.append("unknown_status")

    raw_language = row["original_language"]
    if raw_language is not None and "\x00" in raw_language:
        reasons.append("nul_in_original_language")

    passed_tests = None
    total_tests = None
    accuracy = row["accuracy"]
    if accuracy is not None:
        match = re.fullmatch(r"([0-9]+)/([0-9]+)", accuracy)
        if match is not None:
            passed_tests = int(match.group(1))
            total_tests = int(match.group(2))
            if passed_tests > MAX_INTEGER:
                reasons.append("source_passed_tests_out_of_range")
            if total_tests < 1 or total_tests > MAX_INTEGER:
                reasons.append("source_total_tests_out_of_range")

    attempt_number = row["attempt_number"]
    if attempt_number is not None and not (
        1 <= attempt_number <= MAX_INTEGER
    ):
        reasons.append("attempt_number_out_of_range")

    if reasons:
        return SubmissionMapping(
            values=None,
            reasons=reasons,
            cast_failures=cast_failures,
        )

    return SubmissionMapping(
        values={
            "id": "codenet:" + row["submission_id"],
            "learnerId": "codenet:" + row["user_id"],
            "problemId": "codenet-" + row["problem_id"],
            "source": SourcePlatform.CODENET,
            "sourceSubmissionId": row["submission_id"],
            "originalLanguage": language,
            "sourceLanguageRaw": raw_language,
            "code": row["code"],
            "submittedAt": row["submitted_at"],
            "attemptNumber": attempt_number,
            "compiles": source_compiles(verdict),
            "sourceStatus": raw_status,
            "sourceStatusNorm": verdict,
            "sourcePassedTests": passed_tests,
            "sourceTotalTests": total_tests,
            "cpuTimeMs": row["cpu_time_ms"],
            "memoryKb": row["memory_kb"],
            "codeSizeBytes": row["code_size_bytes"],
        },
        cast_failures=cast_failures,
    )