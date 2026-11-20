
from __future__ import annotations

import io
import json
import secrets
from datetime import UTC, datetime
from hmac import compare_digest

from flask import (
    Blueprint,
    Response,
    abort,
    current_app,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from flask.typing import ResponseReturnValue
from sqlalchemy import select
from werkzeug.security import check_password_hash

from app.extensions import db
from app.models.label import QualityScore
from app.models.template_agreement import EvalSetScoringConfig, TemplateAgreement
from app.models.warehouse import Submission
from app.scoring.checklist import preview_checklist
from app.scoring.checklist_service import checklist_view
from app.scoring.compact import preview as compact_preview
from app.scoring.compact import uses_compact
from app.scoring.conditions import uses_conditions
from app.scoring.conditions_view import catalog_view, condition_view
from app.scoring.display import FORMATTER, highlighted_code
from app.scoring.export import (
    ExportForbidden,
    export_scores_csv,
    set_is_submitted,
)
from app.scoring.hints_v15 import navigation_hints
from app.scoring.rendering import rubric_markdown, rubric_plain, statement_document
from app.scoring.rubric_v15 import (
    REPEAT_COUNTS,
    SOURCE,
    score_version,
    workbench_catalog,
)
from app.scoring.service import (
    RATERS,
    ScoringNotFound,
    ScoringRejected,
    commit_score,
    commit_submission,
    effective_records,
    find_set,
    indentation_hints,
    member_rounds,
    ordered_submission_ids,
    previous_experience,
    reference_rubric,
    rubric_context,
    rubric_for_record,
    saved_form,
    score_subject,
    scoring_navigation,
    set_summaries,
    submission_summaries,
)
from app.scoring.set_policy import is_archived, round_label
from app.scoring.template_explanations import explain_template
from app.scoring.template_regions import mask_lines, normalize_mask, template_candidates

scoring = Blueprint("scoring", __name__, url_prefix="/score", template_folder="templates")
scoring.add_app_template_filter(rubric_markdown, "rubric_md")
scoring.add_app_template_filter(rubric_plain, "rubric_plain")


@scoring.after_app_request
def public_math_fonts(response):
    if request.path.startswith("/static/vendor/katex/fonts/"):
        response.headers["Access-Control-Allow-Origin"] = "*"
    return response


def _csrf_token():
    if "scoring_csrf" not in session:
        session["scoring_csrf"] = secrets.token_urlsafe(32)
    return session["scoring_csrf"]


@scoring.context_processor
def scoring_context() -> dict[str, object]:
    return {
        "csrf_token": _csrf_token,
        "current_rater": session.get("scoring_rater"),
    }


@scoring.before_request
def protect_scoring() -> ResponseReturnValue:
    users = current_app.config.get("SCORER_USERS", {})
    if not isinstance(users, dict) or set(users) != RATERS:
        return (
            "Chưa cấu hình người chấm. "
            "Cần đặt SCORER_USERS_B64 hợp lệ cho hau và khoi.",
            503,
        )

    if request.endpoint != "scoring.login":
        if session.get("scoring_rater") not in RATERS:
            return redirect(url_for("scoring.login"))

    if request.method == "POST":
        expected = session.get("scoring_csrf")
        supplied = request.form.get("csrf_token")
        if (
            not isinstance(expected, str)
            or not isinstance(supplied, str)
            or not compare_digest(expected, supplied)
        ):
            abort(400, description="CSRF token không hợp lệ.")


@scoring.route("/login", methods=["GET", "POST"])
def login() -> ResponseReturnValue:
    error = None
    if request.method == "POST":
        name = request.form.get("username", "")
        password = request.form.get("password", "")
        users = current_app.config["SCORER_USERS"]
        valid = False
        if name in RATERS:
            try:
                valid = check_password_hash(users[name], password)
            except (ValueError, TypeError):
                valid = False
        if valid:
            session.clear()
            session["scoring_rater"] = name
            _csrf_token()
            return redirect(url_for("scoring.index"))
        error = "Tên đăng nhập hoặc mật khẩu không đúng."

    return render_template("scoring/login.html", error=error)


@scoring.post("/logout")
def logout() -> ResponseReturnValue:
    session.clear()
    return redirect(url_for("scoring.login"))


def _get_set(eval_set_id):
    try:
        return find_set(db.session, eval_set_id)
    except ScoringNotFound:
        abort(404)


@scoring.get("/")
def index() -> ResponseReturnValue:
    rater = session["scoring_rater"]
    rows = set_summaries(db.session, rater)
    return render_template("scoring/index.html", rows=rows)


def _set_detail_page(eval_set, *, error=None, status=200):
    eval_set_id = eval_set.id
    rater = session["scoring_rater"]
    active_round = _round_query()
    rounds = member_rounds(db.session, eval_set_id)
    rows = submission_summaries(db.session, eval_set_id, rater, active_round)
    return render_template(
        "scoring/set_detail.html",
        eval_set=eval_set,
        rows=rows,
        submitted=set_is_submitted(db.session, eval_set_id, rater),
        other_rater="khoi" if rater == "hau" else "hau",
        error=error,
        active_round=active_round, has_rounds=bool(rounds), round_label=round_label(eval_set), archived=is_archived(eval_set_id),
    ), status


def _round_query():
    value = request.args.get("round")
    if value is None:
        return None
    if value not in ("1", "2"):
        abort(400, description="Vòng/lượt phải là 1 hoặc 2.")
    return int(value)


@scoring.get("/<eval_set_id>/")
def set_detail(eval_set_id: str) -> ResponseReturnValue:
    return _set_detail_page(_get_set(eval_set_id))


@scoring.post("/<eval_set_id>/submit")
def submit(eval_set_id: str) -> ResponseReturnValue:
    _get_set(eval_set_id)
    try:
        commit_submission(db.session, eval_set_id, session["scoring_rater"])
    except ScoringRejected as rejected:
        return _set_detail_page(
            _get_set(eval_set_id),
            error=str(rejected),
            status=400,
        )
    return redirect(url_for(
        "scoring.set_detail", eval_set_id=eval_set_id
    ))


@scoring.get("/<eval_set_id>/export/<rater_id>.csv")
def export(eval_set_id: str, rater_id: str) -> ResponseReturnValue:
    _get_set(eval_set_id)
    if rater_id not in RATERS:
        abort(404)
    try:
        data = export_scores_csv(
            db.session,
            eval_set_id,
            rater_id,
            session["scoring_rater"],
        )
    except ExportForbidden as rejected:
        abort(403, description=str(rejected))
    return send_file(
        io.BytesIO(data),
        mimetype="text/csv",
        as_attachment=True,
        download_name=f"{rater_id}_{eval_set_id}.csv",
        max_age=0,
    )


@scoring.route(
    "/<eval_set_id>/<submission_id>",
    methods=["GET", "POST"],
)
def score_submission(eval_set_id: str, submission_id: str) -> ResponseReturnValue:
    eval_set = _get_set(eval_set_id)
    try:
        subject = score_subject(db.session, eval_set_id, submission_id)
    except ScoringNotFound:
        abort(404)
    submission, problem = subject.submission, subject.problem
    rounds = member_rounds(db.session, eval_set_id)
    active_round = _round_query()
    if active_round is not None and rounds.get(submission_id) != active_round:
        abort(404)
    active_round = active_round or rounds.get(submission_id)
    rater = session["scoring_rater"]
    current = effective_records(
        db.session, eval_set_id, rater
    ).get(submission_id)
    config = db.session.get(EvalSetScoringConfig, eval_set_id)
    version = score_version(current, config, rubric_context(current).record_config_id)
    if version == "v1.5":
        return _score_v15(eval_set, submission, problem, current, rater, active_round, config)
    values = saved_form(db.session, current)
    if current is None:
        values["raterExperience"] = previous_experience(db.session, rater)
    error = None
    status = 200
    conditions_mode = rubric_context(current).record_config_id == "v1.4" or rubric_context(current).record_config_id == "v1.3" and uses_conditions(current)
    compact_mode = rubric_context(current).record_config_id == "v1.3" and not conditions_mode and uses_compact(current)
    barem_first = not session.get("compact_seen", False)
    if compact_mode:
        session.setdefault("compact_session", secrets.token_hex(8))
        session["compact_seen"] = True
    definitions_open = not session.get("checklist_seen", False)
    if rubric_context(current).record_config_id == "v1.3":
        session["checklist_seen"] = True

    if request.method == "POST":
        action = request.form.get("action")
        if action not in ("save", "next"):
            abort(400, description="Thao tác không hợp lệ.")

        values = request.form.to_dict()
        try:
            commit_score(
                db.session,
                eval_set_id,
                submission_id,
                rater,
                values,
            )
        except ScoringRejected as rejected:
            error = str(rejected)
            status = 400
        else:
            session["scoring_previous_problem"] = {
                "set": eval_set_id, "problem": submission.problemId,
            }
            if action == "next":
                identifiers = ordered_submission_ids(
                    db.session, eval_set_id, rater, active_round
                )
                position = identifiers.index(submission_id) + 1
                if position == len(identifiers):
                    return redirect(url_for(
                        "scoring.set_detail", eval_set_id=eval_set_id, round=active_round
                    ))
                submission_id = identifiers[position]
            return redirect(url_for(
                "scoring.score_submission",
                eval_set_id=eval_set_id,
                submission_id=submission_id,
                round=active_round,
            ))

    return render_template(
        "scoring/score_workbench.html" if rubric_context(current).record_config_id == 'v1.4' else "scoring/score_conditions.html" if conditions_mode else "scoring/score_compact.html" if compact_mode else "scoring/score.html",
        eval_set=eval_set,
        submission=submission,
        problem=problem,
        navigation=scoring_navigation(db.session, eval_set_id, submission_id, rater, active_round),
        active_round=active_round, round_label=round_label(eval_set), archived=is_archived(eval_set_id),
        previous_problem=session.get("scoring_previous_problem"),
        highlighted=highlighted_code(submission.code, submission.originalLanguage),
        hints=indentation_hints(submission.code, submission.originalLanguage),
        line_numbers=range(1, submission.code.count("\n") + 2),
        rubric=rubric_for_record(current),
        rubric_info=rubric_context(current),
        highlight_css=FORMATTER.get_style_defs([".source-code", ".workbench-lines"] if rubric_context(current).record_config_id == 'v1.4' else ".source-code"),
        values=values,
        checklist_view=checklist_view(db.session, submission, problem, rubric_context(current).record_config_id, values, compact_mode),
        condition_catalog=catalog_view(rubric_context(current).record_config_id) if conditions_mode else None, conditions_data=condition_view(values) if conditions_mode else None,
        compact_session=session.get("compact_session", ""), barem_first=barem_first,
        definitions_open=definitions_open,
        submitted=current is not None and current[0].submittedAt is not None,
        error=error,
    ), status


@scoring.post("/<eval_set_id>/<submission_id>/suggest")
def suggest_levels(eval_set_id, submission_id):
    try:
        subject = score_subject(db.session, eval_set_id, submission_id)
        current = effective_records(db.session, eval_set_id, session["scoring_rater"]).get(submission_id)
        if rubric_context(current).record_config_id != "v1.3":
            abort(400)
        if uses_compact(current):
            results = compact_preview(request.form.get("checklist"), subject.submission.code)
            return jsonify({key: {"error": value["error"]} if "error" in value else {"level": value["suggestion"].level, "reasons_html": [str(rubric_markdown(r)) for r in value["suggestion"].reasons], "evidence": value["evidence"]} for key, value in results.items()})
        suggestions = preview_checklist(request.form.get("checklist"), subject.submission.code)
        result = {}
        for key, suggestion in suggestions.items():
            result[key] = {"level": suggestion.level, "reasons_html": [str(rubric_markdown(r)) for r in suggestion.reasons]}
        return jsonify(result)
    except ScoringNotFound:
        abort(404)
    except ValueError as exc:
        return jsonify(error=str(exc)), 400


@scoring.get("/rubric/<version>")
def rubric_reference(version: str) -> ResponseReturnValue:
    if version == "v1.5":
        return render_template("scoring/rubric_v15_reference.html", source=SOURCE.read_text(encoding="utf-8"))
    try:
        rubric = reference_rubric(version)
    except ScoringNotFound:
        abort(404)
    return render_template("scoring/rubric_reference.html", rubric=rubric)


@scoring.post('/<eval_set_id>/<submission_id>/aids')
def masked_aids(eval_set_id, submission_id):
    """Recompute advice for the rater's unsaved mask, without writing a record."""
    try:
        subject = score_subject(db.session, eval_set_id, submission_id)
        current = effective_records(db.session, eval_set_id, session['scoring_rater']).get(submission_id)
        if rubric_context(current).record_config_id != 'v1.4':
            abort(400)
        code = subject.submission.code
        mask = normalize_mask(json.loads(request.form.get('template_mask', '{}')), len(code.splitlines()))
        view = checklist_view(db.session, subject.submission, subject.problem, 'v1.4', {'checklist': json.dumps({'template_mask': mask})})
        return jsonify(view.aids)
    except ScoringNotFound:
        abort(404)
    except (ValueError, TypeError) as exc:
        return jsonify(error=str(exc)), 400


@scoring.get('/<eval_set_id>/<submission_id>/template-explanation')
def template_explanation(eval_set_id, submission_id):
    try:
        subject = score_subject(db.session, eval_set_id, submission_id)
        current = effective_records(db.session, eval_set_id, session['scoring_rater']).get(submission_id)
        if rubric_context(current).record_config_id != 'v1.4':
            abort(400)
        return jsonify(explain_template(subject.submission.code, subject.submission.originalLanguage,
                                        int(request.args.get('start', '')), int(request.args.get('end', ''))))
    except ScoringNotFound:
        abort(404)
    except (ValueError, TypeError) as exc:
        return jsonify(error=str(exc)), 400

@scoring.get("/<eval_set_id>/<submission_id>/original")
def original_code(eval_set_id: str, submission_id: str) -> ResponseReturnValue:
    _get_set(eval_set_id)
    try:
        submission = score_subject(db.session, eval_set_id, submission_id).submission
    except ScoringNotFound:
        abort(404)
    response = Response(submission.code.encode("utf-8"), content_type="text/plain; charset=utf-8")
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    return response


@scoring.get("/<eval_set_id>/<submission_id>/statement")
def problem_statement(eval_set_id, submission_id):
    try:
        subject = score_subject(db.session, eval_set_id, submission_id)
    except ScoringNotFound:
        abort(404)
    document = statement_document(subject.problem.statement, subject.problem.sourcePlatform,
                                  url_for("static", filename="", _external=True))
    response = Response(document, content_type="text/html; charset=utf-8")
    response.headers["Content-Security-Policy"] = "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; base-uri 'none'; form-action 'none'"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    return response


def _score_v15(eval_set, submission, problem, current, rater, active_round, config):
    set_id, sid = eval_set.id, submission.id
    agreement = db.session.get(TemplateAgreement, (set_id, sid))
    if config and config.require_template_agreement and (agreement is None or agreement.confirmed_by is None):
        if request.method == "POST":
            abort(409, description="Cần thống nhất template trước khi chấm.")
        return redirect(url_for("scoring.agree_template", eval_set_id=set_id, submission_id=sid))

    values = saved_form(db.session, current)
    error = None
    if request.method == "POST":
        action = request.form.get("action")
        if action not in ("save", "next"):
            abort(400)
        values = request.form.to_dict()
        try:
            commit_score(db.session, set_id, sid, rater, values)
        except ScoringRejected as rejected:
            error = str(rejected)
        else:
            if action == "next":
                ids = ordered_submission_ids(db.session, set_id, rater, active_round)
                position = ids.index(sid) + 1
                if position == len(ids):
                    return redirect(url_for("scoring.set_detail", eval_set_id=set_id, round=active_round))
                sid = ids[position]
            return redirect(url_for("scoring.score_submission", eval_set_id=set_id, submission_id=sid, round=active_round))
    mask = agreement.mask if agreement and agreement.confirmed_by else {"confirmed": [], "kept": []}
    try:
        payload = json.loads(values.get("checklist", "{}"))
        entries = payload["criteria"] if payload.get("schema_version") == 5 else {}
        if not isinstance(entries, dict):
            entries = {}
    except (ValueError, TypeError, KeyError, AttributeError):
        entries = {}
        payload = {}
    conditions = {}
    for criterion, entry in entries.items():
        if not isinstance(entry, dict) or not isinstance(entry.get("selected"), dict):
            continue
        selection = entry["selected"]
        conditions[criterion] = {
            "conditions": list(selection),
            "evidence": {key: lines for key, lines in selection.items() if key not in REPEAT_COUNTS},
            "copies": {key: lines for key, lines in selection.items() if key in REPEAT_COUNTS},
            "extras": {"B1-5": {"merge_reason": payload.get("repeat_reason", "")}} if criterion == "B1" else {},
        }
    view = checklist_view(db.session, submission, problem, "v1.4", {"checklist": json.dumps({"template_mask": mask})})
    view.aids.update(
        template_candidates=[],
        v15_hints=navigation_hints(submission.code, submission.originalLanguage, mask_lines(mask)),
    )
    return render_template(
        "scoring/score_workbench.html", eval_set=eval_set, submission=submission, problem=problem,
        workbench_version="v1.5", condition_catalog=workbench_catalog(rubric_markdown), conditions_data=conditions,
        show_template_agreement=bool(config and config.require_template_agreement),
        values=values, error=error, active_round=active_round, archived=is_archived(set_id),
        submitted=current is not None and current[0].submittedAt is not None,
        navigation=scoring_navigation(db.session, set_id, sid, rater, active_round), round_label=round_label(eval_set),
        checklist_view=view, highlighted=highlighted_code(submission.code, submission.originalLanguage),
        hints=indentation_hints(submission.code, submission.originalLanguage),
        line_numbers=range(1, submission.code.count("\n") + 2),
        highlight_css=FORMATTER.get_style_defs([".source-code", ".workbench-lines"]),
    ), (400 if error else 200)


@scoring.route("/<eval_set_id>/<submission_id>/template-agreement", methods=["GET", "POST"])
def agree_template(eval_set_id, submission_id):
    eval_set = _get_set(eval_set_id)
    config = db.session.get(EvalSetScoringConfig, eval_set_id)
    if not config or config.rubric_id != "v1.5" or not config.require_template_agreement or is_archived(eval_set_id):
        abort(404)
    try:
        subject = score_subject(db.session, eval_set_id, submission_id)
    except ScoringNotFound:
        abort(404)
    submission = subject.submission
    key = (eval_set_id, submission_id)
    rater = session["scoring_rater"]
    error = None
    single = config.template_agreement_mode == "single"
    if request.method == "POST":
        # Scoring uses the same lock before reading the agreed mask.
        db.session.execute(select(Submission.id).where(
            Submission.id == submission_id,
        ).with_for_update()).scalar_one()
    agreement = db.session.get(TemplateAgreement, key, populate_existing=True)
    if request.method == "POST":
        action = request.form.get("action")
        try:
            if action == "reopen" and single and agreement and agreement.confirmed_by == rater:
                if _has_submission_scores(submission_id):
                    raise ValueError("Bài đã có bản ghi chấm, không thể mở lại template.")
                agreement.proposed_by = rater
                agreement.confirmed_by = None
                agreement.confirmed_at = None
                agreement.agreement_mode = "single"
            elif agreement and agreement.confirmed_by:
                raise ValueError("Template đã thống nhất.")
            elif (single and action == "confirm_single") or (not single and action == "propose"):
                if single and agreement and agreement.agreement_mode == "single" and agreement.proposed_by != rater:
                    raise ValueError("Chỉ người đã mở lại template mới được sửa.")
                ranges = []
                for part in request.form.get("ranges", "").split(","):
                    if not part.strip():
                        continue
                    start, separator, end = part.strip().partition("-")
                    ranges.append({"start": int(start), "end": int(end if separator else start), "source": "manual"})
                mask = normalize_mask({"confirmed": ranges, "kept": []}, len(submission.code.splitlines()))
                if agreement is None:
                    agreement = TemplateAgreement(eval_set_id=eval_set_id, submission_id=submission_id)
                    db.session.add(agreement)
                agreement.proposed_by = rater
                agreement.mask = mask
                agreement.agreement_mode = "single" if single else "dual"
                if single:
                    agreement.confirmed_by = rater
                    agreement.confirmed_at = datetime.now(UTC)
            elif not single and action == "confirm" and agreement and agreement.proposed_by != rater:
                if request.form.get("proposal") != _proposal_fingerprint(agreement):
                    raise ValueError("Đề xuất đã thay đổi. Đọc lại trước khi xác nhận.")
                agreement.confirmed_by = rater
                agreement.agreement_mode = "dual"
                agreement.confirmed_at = datetime.now(UTC)
            else:
                raise ValueError("Người xác nhận phải khác người đề xuất.")
            db.session.commit()
        except ValueError as rejected:
            db.session.rollback()
            error = str(rejected)
        else:
            return redirect(url_for("scoring.agree_template", eval_set_id=eval_set_id, submission_id=submission_id))
    return render_template(
        "scoring/template_agreement.html", eval_set=eval_set, submission=submission, agreement=agreement,
        candidates=template_candidates(submission.code, submission.originalLanguage), error=error,
        excluded=mask_lines(agreement.mask) if agreement else set(),
        proposal=_proposal_fingerprint(agreement) if agreement else "",
        single=single,
        can_reopen=bool(single and agreement and agreement.confirmed_by == rater and not _has_submission_scores(submission_id)),
    ), (400 if error else 200)


def _has_submission_scores(submission_id):
    return db.session.scalar(select(select(QualityScore.id).where(
        QualityScore.submissionId == submission_id,
    ).exists()))


def _proposal_fingerprint(agreement):
    import hashlib

    payload = json.dumps([agreement.proposed_by, agreement.mask], sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()
