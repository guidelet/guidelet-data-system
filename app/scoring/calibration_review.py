"""Review and materialize a practice set from its approved proposal."""
import hashlib
import json
from collections import Counter
from pathlib import Path

import click
from flask import abort, redirect, render_template, request, session, url_for
from flask.cli import with_appcontext
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import aliased

from app.extensions import db
from app.models.eval import CalibrationProposal, EvalSet, EvalSetMember
from app.models.template_agreement import EvalSetScoringConfig
from app.models.types import EvalSetRole, Verdict
from app.models.warehouse import Problem, Submission
from app.scoring.code_aids import analyze_code
from app.scoring.display import FORMATTER, highlighted_code
from app.scoring.rendering import statement_document
from app.scoring.routes import scoring
from app.warehouse.doubled_newlines import inspect_doubled_lf

SIZE = 8


def population(proposal):
    member = aliased(EvalSetMember)
    excluded = select(member.submissionId).where(
        member.submissionId == Submission.id,
        member.evalSetId.startswith(proposal.plan["filters"]["excluded_set_prefix"], autoescape=True),
    ).exists()
    rows = db.session.execute(
        select(Submission, Problem, EvalSetMember).join(
            EvalSetMember, EvalSetMember.submissionId == Submission.id
        ).join(Problem, Problem.id == Submission.problemId).where(
            EvalSetMember.evalSetId == proposal.gold_set_id, ~excluded,
            Submission.originalLanguage.in_(proposal.plan["filters"]["languages"]),
            Submission.sourceStatusNorm.is_not(None),
        )
    )
    return {sub.id: (sub, problem, member) for sub, problem, member in rows
            if inspect_doubled_lf(sub.code).group == "unaffected"}


def cell(submission):
    return (submission.source.value, submission.originalLanguage.value, submission.sourceStatusNorm == Verdict.AC)


def alternatives(proposal, slot, pool):
    used = {item["submission_id"] for item in proposal.review["items"]}
    desired = tuple(slot["cell"])
    candidates = [sid for sid, (sub, _, _) in pool.items() if sid not in used and cell(sub) == desired]
    return sorted(candidates, key=lambda sid: hashlib.sha256(
        f'{proposal.plan["seed"]}:{slot["submission_id"]}:{sid}'.encode()
    ).digest())[:3]


def load_proposal(payload):
    """The supplied IDs and reasons come from the private reviewed inventory."""
    required = {"id", "target_set_id", "gold_set_id", "seed", "rubric_id", "require_template_agreement", "filters", "items"}
    if not isinstance(payload, dict) or set(payload) != required:
        raise ValueError("Thiếu thông tin đề xuất.")
    plan = {key: payload[key] for key in ("seed", "rubric_id", "require_template_agreement", "filters")}
    filters = plan["filters"]
    if (type(plan["seed"]) is not int or not 0 <= plan["seed"] < 2**63 or plan["rubric_id"] != "v1.5"
            or plan["require_template_agreement"] is not True
            or filters != {"excluded_set_prefix": "CAL-", "languages": ["CPP", "JAVA", "PYTHON"], "doubled_lf": "unaffected"}):
        raise ValueError("Tiêu chí hoặc cấu hình bộ hiệu chỉnh không hợp lệ.")
    if any(not isinstance(payload[k], str) or not payload[k] or "/" in payload[k] for k in ("id", "target_set_id", "gold_set_id")):
        raise ValueError("Mã đề xuất hoặc mã bộ không hợp lệ.")
    items = payload["items"]
    if (not isinstance(items, list) or len(items) != SIZE or any(
        not isinstance(item, dict) or set(item) != {"submission_id", "reason"}
        or not all(isinstance(v, str) and v.strip() for v in item.values()) for item in items
    ) or len({item["submission_id"] for item in items}) != SIZE):
        raise ValueError("Cần tám bài khác nhau, mỗi bài có lý do chọn.")
    plan["initial_items"] = items
    existing = db.session.get(CalibrationProposal, payload["id"])
    if existing:
        if existing.plan == plan and existing.target_set_id == payload["target_set_id"] and existing.gold_set_id == payload["gold_set_id"]:
            return existing
        raise ValueError("Mã đề xuất đã dùng cho nội dung khác.")
    gold = db.session.get(EvalSet, payload["gold_set_id"])
    if gold is None or gold.role != EvalSetRole.GOLD or db.session.get(EvalSet, payload["target_set_id"]):
        raise ValueError("Bộ nguồn hoặc tên bộ đích không hợp lệ.")
    proposal = CalibrationProposal(id=payload["id"], target_set_id=payload["target_set_id"],
                                   gold_set_id=payload["gold_set_id"], plan=plan)
    pool = population(proposal)
    if any(item["submission_id"] not in pool for item in items):
        raise ValueError("Có bài nằm ngoài quần thể của đề xuất.")
    proposal.review = {
        "items": [{**item, "cell": list(cell(pool[item["submission_id"]][0])), "approved_by": None} for item in items],
        "changes": [],
    }
    db.session.add(proposal)
    return proposal


@click.command("load-calibration-proposal")
@click.argument("manifest", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@with_appcontext
def load_calibration_proposal(manifest):
    """Load a private review proposal without creating an evaluation set."""
    try:
        proposal = load_proposal(json.loads(manifest.read_text(encoding="utf-8-sig")))
        identifier = proposal.id
        db.session.commit()
    except (OSError, ValueError, IntegrityError) as exc:
        db.session.rollback()
        message = "Đề xuất hoặc tên bộ đích đã tồn tại." if isinstance(exc, IntegrityError) else str(exc)
        raise click.ClickException(message) from exc
    click.echo(f"/score/calibration-review/{identifier}")


def create_set(proposal, items, pool, rater):
    if len(items) != SIZE or not all(item["approved_by"] for item in items):
        raise ValueError("Cần duyệt cả tám bài trước khi tạo bộ.")
    if any(item["submission_id"] not in pool or tuple(item["cell"]) != cell(pool[item["submission_id"]][0]) for item in items):
        raise ValueError("Quần thể đã thay đổi. Kiểm tra lại các bài.")
    if db.session.get(EvalSet, proposal.target_set_id):
        raise ValueError("Tên bộ đích đã tồn tại.")
    target = EvalSet(
        id=proposal.target_set_id, role=EvalSetRole.CALIBRATION, parentSetId=proposal.gold_set_id,
        randomSeed=proposal.plan["seed"], scriptGitSha="calibration-review",
        manifest={"proposal_id": proposal.id, "seed": proposal.plan["seed"], "filters": proposal.plan["filters"],
                  "members": items, "changes": proposal.review["changes"], "created_by": rater},
    )
    db.session.add(target)
    db.session.flush()
    for item in items:
        sid = item["submission_id"]
        member = pool[sid][2]
        db.session.add(EvalSetMember(
            evalSetId=target.id, submissionId=sid, langGroup=member.langGroup, statusGroup=member.statusGroup,
            codeSizeTercile=member.codeSizeTercile, errorPosition=member.errorPosition, sparseCell=member.sparseCell,
        ))
    db.session.add(EvalSetScoringConfig(eval_set_id=target.id, rubric_id=proposal.plan["rubric_id"],
                                      require_template_agreement=proposal.plan["require_template_agreement"]))
    proposal.created_set_id = target.id


def write_review(proposal, pool):
    items = [dict(item) for item in proposal.review["items"]]
    rater = session["scoring_rater"]
    action = request.form.get("action")
    if action == "create":
        create_set(proposal, items, pool, rater)
        return
    try:
        index = int(request.form.get("slot", ""))
        if index < 0:
            raise IndexError
        item = items[index]
    except (ValueError, IndexError) as exc:
        raise ValueError("Vị trí bài không hợp lệ.") from exc
    expected = request.form.get("submission_id")
    replacement = request.form.get("replacement")
    if action == "replace" and replacement == item["submission_id"] and expected != replacement:
        return
    if expected != item["submission_id"]:
        raise ValueError("Bài đã đổi. Hãy tải lại trang.")
    changes = list(proposal.review["changes"])
    if action == "approve":
        if expected not in pool or tuple(item["cell"]) != cell(pool[expected][0]):
            raise ValueError("Bài không còn đúng ô của đề xuất. Hãy đổi bài.")
        item["approved_by"] = item["approved_by"] or rater
    elif action == "replace" and replacement in alternatives(proposal, item, pool):
        changes.append({"slot": index, "from": expected, "to": replacement, "by": rater,
                        "previous_approver": item["approved_by"]})
        item.update(submission_id=replacement, approved_by=None, reason="Đổi bài cùng ô để hiệu chỉnh.")
    else:
        raise ValueError("Bài thay thế không hợp lệ hoặc đã hết bài trong ô.")
    proposal.review = {"items": items, "changes": changes}


@scoring.route("/calibration-review/<proposal_id>", methods=["GET", "POST"])
def calibration_review(proposal_id):
    error = None
    if request.method == "POST":
        proposal = db.session.scalar(select(CalibrationProposal).where(
            CalibrationProposal.id == proposal_id).with_for_update())
        if proposal is None:
            abort(404)
        try:
            if proposal.created_set_id is None:
                if request.form.get("action") == "create":
                    db.session.execute(text("LOCK TABLE eval_set_member IN SHARE ROW EXCLUSIVE MODE"))
                write_review(proposal, population(proposal))
            db.session.commit()
        except (ValueError, IntegrityError) as exc:
            db.session.rollback()
            error = "Cấu hình hoặc tên bộ bị trùng. Kiểm tra và thử lại." if isinstance(exc, IntegrityError) else str(exc)
        else:
            return redirect(url_for("scoring.calibration_review", proposal_id=proposal_id))
    proposal = db.session.get(CalibrationProposal, proposal_id)
    if proposal is None:
        abort(404)
    pool = population(proposal)
    rows = []
    previews = set()
    for index, item in enumerate(proposal.review["items"]):
        sid = item["submission_id"]
        sub = db.session.get(Submission, sid)
        problem = db.session.get(Problem, sub.problemId)
        candidates = alternatives(proposal, item, pool) if not proposal.created_set_id and request.args.get("swap") == str(index) else []
        previews.update(candidates)
        rows.append({"item": item, "id": sid, "problem": problem, "candidates": [(candidate, pool[candidate][1].title) for candidate in candidates],
                     "code_lines": analyze_code(sub.code, sub.originalLanguage)["code_lines"],
                     "eligible": sid in pool and tuple(item["cell"]) == cell(sub)})
    coverage = Counter((item["cell"][1], item["cell"][2]) for item in proposal.review["items"])
    selected_id = request.args.get("submission")
    if selected_id and selected_id not in previews | {row["id"] for row in rows}:
        abort(404)
    selected = db.session.get(Submission, selected_id) if selected_id else None
    selected_problem = db.session.get(Problem, selected.problemId) if selected else None
    return render_template(
        "scoring/calibration_review.html", proposal=proposal, rows=rows, coverage=coverage,
        ready=all(row["eligible"] and row["item"]["approved_by"] for row in rows), error=error,
        selected=selected, preview=highlighted_code(selected.code, selected.originalLanguage) if selected else None,
        statement=statement_document(selected_problem.statement, selected_problem.sourcePlatform,
                                     url_for("static", filename="", _external=True)) if selected_problem else None,
        source_css=FORMATTER.get_style_defs(".source-code"),
    ), (400 if error else 200)
