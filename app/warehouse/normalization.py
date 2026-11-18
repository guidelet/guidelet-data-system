"""Transactional, manifest-bound data migration and journal-aware ingestion."""
import hashlib
import json
import re

from sqlalchemy import delete, func, select, text

from app.common.uow import UnitOfWork
from app.models import (
    CalibrationRecord,
    EvidenceLine,
    NormalizationJournal,
    NormalizationScoreSnapshot,
    QualityScore,
    Submission,
)
from app.warehouse.doubled_newlines import RULE, inspect_doubled_lf, preview_doubled_lf
from app.warehouse.normalization_mapping import convert_record


def digest(code):
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


def record_snapshot(session, qid):
    def rows(table, order):
        return list(session.scalars(text(f'SELECT to_jsonb(t) FROM {table} t WHERE t."qualityScoreId"=:id ORDER BY {order}'), {"id": qid}))
    return {
        "quality_score": session.scalar(text("SELECT to_jsonb(t) FROM quality_score t WHERE id=:id"), {"id": qid}),
        "criterion_scores": rows("criterion_score", 't."criterionId"'),
        "evidence": rows("evidence_line", 't."criterionId",t."lineNumber"'),
        "calibration_records": rows("calibration_record", "t.id"),
    }


def records_digest(records):
    return digest(json.dumps(records, sort_keys=True, ensure_ascii=False, separators=(",", ":")))


def validate_manifest(manifest):
    if not isinstance(manifest, dict) or set(manifest) != {"rule", "submissions"} or manifest["rule"] != RULE:
        raise ValueError("Expected a doubled-lf-v1 approval manifest")
    entries = manifest["submissions"]
    if not isinstance(entries, list) or not entries:
        raise ValueError("Empty approval manifest")
    seen = set()
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {"id", "sha256_before", "sha256_after", "records_sha256"}:
            raise ValueError("Manifest must bind code and scoring records")
        if not isinstance(entry["id"], str) or not entry["id"] or entry["id"] in seen:
            raise ValueError("Invalid or duplicate submission approval")
        seen.add(entry["id"])
        if any(not isinstance(entry[k], str) or not re.fullmatch(r"[0-9a-f]{64}", entry[k]) for k in ("sha256_before", "sha256_after", "records_sha256")):
            raise ValueError("Invalid manifest hash")
    return sorted(entries, key=lambda e: e["id"])


def migrate_manifest(session, manifest, *, apply=False):
    entries = validate_manifest(manifest)
    result = {"rule": RULE, "applied": apply, "submissions": [], "pending_review": []}
    with UnitOfWork(session):
        if apply:
            # Exclude concurrent scoring, ingestion, membership and audit writes
            # until every approval has been checked and the whole batch commits.
            session.execute(text("LOCK TABLE submission, quality_score, criterion_score, evidence_line, calibration_record, eval_set_member, normalization_journal, normalization_score_snapshot IN SHARE ROW EXCLUSIVE MODE"))
        else:
            session.execute(text("SET TRANSACTION READ ONLY"))
            assert session.scalar(text("SHOW transaction_read_only")) == "on"
        if session.scalar(select(func.count()).select_from(QualityScore).where(QualityScore.rubricConfigId == "v1.4")):
            raise ValueError("STOP: v1.4 scoring records exist")
        if session.scalar(text("SELECT count(*) FROM calibration_record WHERE checklist->>'version'='v1.4'")):
            raise ValueError("STOP: v1.4 checklist records exist")
        plans = []
        for entry in entries:
            sid = entry["id"]
            submission = session.get(Submission, sid)
            if submission is None:
                raise ValueError("Approved submission is missing")
            journal = session.get(NormalizationJournal, (sid, RULE))
            if journal is not None:
                if journal.sha256Before != entry["sha256_before"] or journal.sha256After != entry["sha256_after"] or digest(submission.code) != journal.sha256After:
                    raise ValueError("Existing journal or current code differs from approval")
                result["submissions"].append({"id": sid, "status": "already_applied"})
                result["pending_review"].extend({"submission_id": sid, **p} for p in journal.pendingReview)
                continue
            before = inspect_doubled_lf(submission.code)
            after = preview_doubled_lf(submission.code)
            if not before.repairable or digest(submission.code) != entry["sha256_before"] or digest(after) != entry["sha256_after"]:
                raise ValueError("Approved source hash or normalization output changed")
            qids = session.scalars(select(QualityScore.id).where(QualityScore.submissionId == sid).order_by(QualityScore.id)).all()
            records = [record_snapshot(session, qid) for qid in qids]
            if records_digest(records) != entry["records_sha256"]:
                raise ValueError("Scoring records changed after approval preflight")
            mapped = [convert_record(record, before.line_count) for record in records]
            pending = [item for _, items in mapped for item in items]
            result["pending_review"].extend({"submission_id": sid, **item} for item in pending)
            result["submissions"].append({"id": sid, "status": "ready", "before_lines": before.line_count,
                "after_lines": inspect_doubled_lf(after).line_count, "scoring_records": len(records), "pending_addresses": len(pending)})
            plans.append((submission, after, records, mapped, pending))
        if apply:
            for submission, after, records, mapped, pending in plans:
                session.add(NormalizationJournal(submissionId=submission.id, rule=RULE,
                    sha256Before=digest(submission.code), sha256After=digest(after), originalCode=submission.code,
                    originalCodeSizeBytes=submission.codeSizeBytes, pendingReview=pending))
                session.flush()
                for record in records:
                    session.add(NormalizationScoreSnapshot(submissionId=submission.id, rule=RULE,
                        qualityScoreId=record["quality_score"]["id"], payload=record))
                # Snapshot rows must exist before changing live evidence/checklists.
                session.flush()
                for converted, _ in mapped:
                    qid = converted["quality_score"]["id"]
                    session.execute(delete(EvidenceLine).where(EvidenceLine.qualityScoreId == qid))
                    session.add_all(EvidenceLine(**evidence) for evidence in converted["evidence"])
                    for cal in converted["calibration_records"]:
                        session.get(CalibrationRecord, cal["id"]).checklist = cal["checklist"]
                submission.code = after
                submission.codeSizeBytes = len(after.encode("utf-8"))
            session.flush()
        result["postcheck"] = {}
        for set_id in ("CAL-0-v2", "CAL-C-v1", "GOLD-v1", "GOLD-v2"):
            counts = {"repairable": 0, "unrepairable": 0, "unaffected": 0}
            codes = session.scalars(text('SELECT s.code FROM submission s JOIN eval_set_member m ON m."submissionId"=s.id WHERE m."evalSetId"=:id'), {"id": set_id})
            for code in codes:
                counts[inspect_doubled_lf(code).group] += 1
            result["postcheck"][set_id] = counts
    return result


def prepare_ingest(session, submissions):
    """Plan new-source normalization without writing, safe during preflight too."""
    prepared, journals = [], []
    if not submissions:
        return prepared, journals
    identifiers = [row["id"] for row in submissions]
    prior = {row.submissionId: row for row in session.scalars(select(NormalizationJournal).where(
        NormalizationJournal.submissionId.in_(identifiers), NormalizationJournal.rule == RULE))}
    stored = {row.id: row for row in session.execute(select(Submission.id, Submission.code).where(Submission.id.in_(identifiers)))}
    for incoming in submissions:
        row = dict(incoming)
        sid = row["id"]
        journal = prior.get(sid)
        existing = stored.get(sid)
        if journal:
            if digest(row["code"]) not in (journal.sha256Before, journal.sha256After) or existing is None or digest(existing.code) != journal.sha256After:
                raise ValueError("Reingest differs from journaled source")
            row["code"] = existing.code
            row["codeSizeBytes"] = len(existing.code.encode("utf-8"))
        elif inspect_doubled_lf(row["code"]).repairable:
            # Existing sources require explicit reviewed migration, not a bypass
            # through an ingest rerun that could invalidate scores/memberships.
            if existing is not None:
                raise ValueError("Existing doubled source requires approved data migration")
            original = row["code"]
            row["code"] = preview_doubled_lf(original)
            row["codeSizeBytes"] = len(row["code"].encode("utf-8"))
            journals.append(NormalizationJournal(submissionId=sid, rule=RULE,
                sha256Before=digest(original), sha256After=digest(row["code"]), originalCode=original,
                originalCodeSizeBytes=incoming.get("codeSizeBytes"), pendingReview=[]))
        prepared.append(row)
    return prepared, journals
