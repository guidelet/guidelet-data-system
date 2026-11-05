"""Table-driven source normalization, with explicit rejected rows."""

import csv
import math
from datetime import UTC, datetime
from pathlib import Path

from app.models.types import Language, License, SourcePlatform, Verdict
from app.warehouse.codenet_mapping import SubmissionMapping
from app.warehouse.inputs import WarehouseInputError


def read_language_map(path: Path) -> dict[str, Language]:
    result = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not {"source", "language_raw", "language"}.issubset(reader.fieldnames or []):
            raise WarehouseInputError("language_map: missing required columns")
        for row in reader:
            if row["source"] != "CODEFORCES":
                continue
            raw = row["language_raw"]
            if not raw or raw in result:
                raise WarehouseInputError(
                    f"language_map: empty or duplicate language {raw!r}"
                )
            result[raw] = Language(row["language"])
    if not result:
        raise WarehouseInputError("language_map: no CODEFORCES mappings")
    return result


def integer(value, field, divisor=1):
    if value is None:
        return None
    numeric = float(value)
    if not math.isfinite(numeric) or numeric < 0 or not numeric.is_integer():
        raise ValueError(f"invalid_{field}")
    converted = int(numeric) // divisor
    if converted > 2_147_483_647:
        raise ValueError(f"out_of_range_{field}")
    return converted


def utf8(value):
    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="strict")
    if not isinstance(value, str):
        raise ValueError("missing_code")
    value.encode("utf-8", errors="strict")
    if "\x00" in value:
        raise ValueError("nul_in_code")
    return value


def map_submission(row, languages, statuses) -> SubmissionMapping:
    reasons = []
    language = languages.get(row.get("programmingLanguage"))
    verdict = statuses.get(row.get("verdict"))
    if language is None:
        reasons.append("unknown_language")
    if verdict is None:
        reasons.append("unknown_status")
    sid = row.get("submission_id")
    if not isinstance(sid, str) or not sid.strip() or "\x00" in sid:
        reasons.append("invalid_submission_id")
    field = "original_code" if row.get("original_code") is not None else "source"
    try:
        code = utf8(row.get(field))
        cpu = integer(row.get("timeConsumedMillis"), "cpu_time")
        memory = integer(row.get("memoryConsumedBytes"), "memory", 1024)
        passed = integer(row.get("passedTestCount"), "passed_tests")
        timestamp = row.get("creationTimeSeconds")
        submitted = (
            datetime.fromtimestamp(float(timestamp), UTC)
            if timestamp is not None
            else None
        )
    except UnicodeError:
        reasons.append("decode_error")
    except (ValueError, OverflowError, OSError) as error:
        reasons.append(str(error))
    if reasons:
        return SubmissionMapping(None, reasons)
    return SubmissionMapping(
        {
            "id": f"codeforces:{sid}",
            "learnerId": f"codeforces:anon:{sid}",
            "problemId": row["canonical_problem_id"],
            "source": SourcePlatform.CODEFORCES,
            "sourceSubmissionId": sid,
            "originalLanguage": language,
            "sourceLanguageRaw": row["programmingLanguage"],
            "code": code,
            "submittedAt": submitted,
            "attemptNumber": None,
            "compiles": False
            if verdict == Verdict.CE
            else (
                True
                if verdict
                in {Verdict.AC, Verdict.WA, Verdict.RTE, Verdict.TLE, Verdict.MLE}
                else None
            ),
            "sourceStatus": row["verdict"],
            "sourceStatusNorm": verdict,
            "sourcePassedTests": passed,
            "sourceTotalTests": None,
            "cpuTimeMs": cpu,
            "memoryKb": memory,
            "codeSizeBytes": len(code.encode("utf-8")),
        }
    )


def map_problem(row):
    sections = [
        row.get("description"),
        row.get("input_format"),
        row.get("output_format"),
    ]
    for example in row.get("examples") or []:
        sections.append(
            f"### Input\n\n```\n{example['input']}\n```\n\n### Output\n\n```\n{example['output']}\n```"
        )
    sections.append(row.get("note"))
    contest, index = str(row["contest_id"]), row["index"]
    result = {
        "id": f"codeforces-{contest}{index}",
        "title": row["title"],
        "statement": "\n\n".join(
            value for value in sections if value is not None and value != ""
        ),
        "sourcePlatform": SourcePlatform.CODEFORCES,
        "sourceId": row["id"],
        "sourceUrl": f"https://codeforces.com/contest/{contest}/problem/{index}",
        "license": License.OPENR1_ODC_BY,
        "externalDifficulty": str(row["rating"])
        if row.get("rating") is not None
        else None,
        "constraintText": f"time_limit={row.get('time_limit')}; memory_limit={row.get('memory_limit')}",
    }
    for value in result.values():
        if isinstance(value, str):
            utf8(value)
    return result
