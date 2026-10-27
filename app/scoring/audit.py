"""Read-only indentation audit service and report rendering, without Flask."""

from __future__ import annotations

import html
import json
import re
from dataclasses import asdict
from pathlib import Path

from pygments.lexers import get_lexer_by_name
from pygments.token import Comment
from sqlalchemy.orm import Session

from app.common.uow import UnitOfWork
from app.scoring.indentation import ALIASES, analyze_indentation
from app.scoring.repository import ScoringRepository
from app.scoring.schemas import (
    AuditedSubmission,
    AuditLine,
    EncodingCheck,
    IndentationAudit,
)

KINDS = ("MIXED", "UNIT", "DEPTH")


class AuditSetNotFound(LookupError):
    """The requested evaluation set does not exist."""


def _encoding_check(identifier, submission):
    if submission is None:
        return EncodingCheck(identifier, False, None, False, None, None, ())
    language = submission.originalLanguage.value
    alias = ALIASES.get(language)
    if alias is None:
        return EncodingCheck(identifier, True, language, False, None, None, ())
    code = submission.code.replace("\r\n", "\n").replace("\r", "\n")
    lines = code.split("\n")
    question_runs = replacement_chars = 0
    examples = set()
    line = 1
    lexer = get_lexer_by_name(alias)
    for _, token, value in lexer.get_tokens_unprocessed(code):
        if token in Comment and token not in Comment.Preproc and token not in Comment.PreprocFile:
            question_runs += len(re.findall(r"\?{2,}", value))
            replacement_chars += value.count("\ufffd")
            for offset, comment_line in enumerate(value.split("\n")):
                if "\ufffd" in comment_line or re.search(r"\?{2,}", comment_line):
                    examples.add(line + offset)
        line += value.count("\n")
    return EncodingCheck(
        identifier, True, language, True, question_runs, replacement_chars,
        tuple(AuditLine(n, lines[n - 1]) for n in sorted(examples)),
    )


def audit_indentation(
    session: Session, eval_set_id: str, check_encoding: tuple[str, ...] = (),
) -> IndentationAudit:
    """Own a fresh READ ONLY transaction through UoW; never persist any data.

    Callers must supply an idle session. An already active transaction is
    rejected by UnitOfWork rather than committing or altering pending work.
    Encoding identifiers are exact DB ids and may belong to other sets.
    """
    with UnitOfWork(session):
        repository = ScoringRepository(session)
        repository.read_only()
        if repository.eval_set(eval_set_id) is None:
            raise AuditSetNotFound(f"Không tìm thấy tập {eval_set_id}.")
        submissions = repository.submissions(repository.member_ids(eval_set_id))
        by_language = {}
        by_kind = dict.fromkeys(KINDS, 0)
        entries = []
        diagnostics = 0
        for submission in sorted(submissions, key=lambda item: item.id):
            language = submission.originalLanguage.value
            findings = tuple(analyze_indentation(submission.code, language))
            source_findings = [finding for finding in findings if finding.line > 0]
            numbers = sorted({finding.line for finding in source_findings})
            counts = by_language.setdefault(language, {
                "total": 0, "affected": 0, **dict.fromkeys(KINDS, 0),
            })
            counts["total"] += 1
            counts["affected"] += bool(numbers)
            for kind in {finding.kind for finding in source_findings}:
                counts[kind] += 1
                by_kind[kind] += 1
            diagnostics += any(finding.line == 0 for finding in findings)
            lines = submission.code.replace("\r\n", "\n").replace("\r", "\n").split("\n")
            entries.append(AuditedSubmission(
                submission.id, language, len(source_findings), len(numbers), findings,
                tuple(AuditLine(n, lines[n - 1]) for n in numbers[:5]),
            ))
        identifiers = tuple(dict.fromkeys(check_encoding))
        encoding_submissions = {
            submission.id: submission for submission in repository.submissions(list(identifiers))
        } if identifiers else {}
        checks = tuple(_encoding_check(identifier, encoding_submissions.get(identifier)) for identifier in identifiers)
        affected = [entry for entry in entries if entry.affected_lines]
        return IndentationAudit(
            eval_set_id, len(entries), len(affected), dict(sorted(by_language.items())),
            by_kind, diagnostics, tuple(entries),
            tuple(sorted(affected, key=lambda entry: (-entry.finding_count, entry.submission_id))[:10]),
            checks,
        )


def _cell(value: object) -> str:
    """Keep source snippets/identifiers literal in Markdown tables."""
    return html.escape(str(value)).replace("|", "&#124;").replace("\n", "&#10;").replace("\r", "&#13;").replace("`", "&#96;")


def render_audit_markdown(report: IndentationAudit) -> str:
    lines = [
        f"# Audit thụt lề: {_cell(report.eval_set_id)}", "",
        "Chỉ là gợi ý, người chấm tự quyết định. Không sửa dữ liệu DB.", "",
        f"Tổng: {report.total_submissions} bài; {report.affected_submissions} bài có phát hiện ở dòng code.",
        f"Chẩn đoán không phân tích được cấu trúc: {report.structure_diagnostics} bài (không tính là dòng code).", "",
        "Số bài có ít nhất một phát hiện theo ngôn ngữ và kind (mỗi bài chỉ đếm một lần trong mỗi kind).", "",
        "| Ngôn ngữ | Tổng | Có phát hiện | MIXED | UNIT | DEPTH |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for language, counts in report.by_language.items():
        lines.append(f"| {_cell(language)} | {counts['total']} | {counts['affected']} | {counts['MIXED']} | {counts['UNIT']} | {counts['DEPTH']} |")
    lines += [f"| Tất cả | {report.total_submissions} | {report.affected_submissions} | {report.by_kind['MIXED']} | {report.by_kind['UNIT']} | {report.by_kind['DEPTH']} |", "", "## 10 bài có nhiều phát hiện nhất", ""]
    if not report.top10:
        lines += ["Không có bài có phát hiện ở dòng code.", ""]
    for entry in report.top10:
        lines += [f"### {_cell(entry.submission_id)} · {entry.language} · {entry.finding_count} phát hiện / {entry.affected_lines} dòng", "",
                  "| Dòng | Kind | Mã nguồn |", "|---:|---|---|"]
        for example in entry.examples:
            kinds = sorted({finding.kind for finding in entry.findings if finding.line == example.line})
            lines.append(f"| {example.line} | {', '.join(kinds)} | <code>{_cell(example.text)}</code> |")
        lines.append("")
    lines += ["## Kiểm tra encoding trong chú thích", "",
              "Chỉ tìm chuỗi `??` liên tiếp và U+FFFD trong token chú thích; không kết luận nguyên nhân hỏng encoding.", ""]
    if not report.encoding_checks:
        lines += ["Không yêu cầu kiểm tra submission id nào.", ""]
    for check in report.encoding_checks:
        lines += [f"### {_cell(check.submission_id)}", ""]
        if not check.found:
            lines += ["Không tìm thấy submission id trong DB.", ""]
        elif not check.comment_scan_supported:
            lines += ["Chưa hỗ trợ nhận diện chú thích của ngôn ngữ này.", ""]
        else:
            lines += [f"Chú thích: {check.question_mark_runs} chuỗi dấu hỏi liên tiếp; {check.replacement_chars} ký tự U+FFFD.", ""]
            for example in check.examples:
                lines.append(f"- Dòng {example.line}: <code>{_cell(example.text)}</code>")
            lines.append("")
    return "\n".join(lines)


def write_audit_report(report: IndentationAudit, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "indentation-audit.json").write_text(
        json.dumps(asdict(report), ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    (out / "indentation-audit.md").write_text(render_audit_markdown(report), encoding="utf-8")
