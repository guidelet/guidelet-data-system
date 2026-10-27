
from __future__ import annotations

import io
import json
import secrets
from hmac import compare_digest

from flask import (
    Blueprint,
    Response,
    abort,
    current_app,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from flask.typing import ResponseReturnValue
from werkzeug.security import check_password_hash

from app.extensions import db
from app.scoring.display import FORMATTER, RUBRIC, highlighted_code, mixed_indentation
from app.scoring.export import (
    ExportForbidden,
    export_scores_csv,
    set_is_submitted,
)
from app.scoring.service import (
    RATERS,
    ScoringNotFound,
    ScoringRejected,
    commit_score,
    commit_submission,
    effective_records,
    find_set,
    previous_experience,
    saved_form,
    score_subject,
    set_summaries,
    shuffled_submission_ids,
    submission_summaries,
)

scoring = Blueprint("scoring", __name__, url_prefix="/score", template_folder="templates")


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
    rows = submission_summaries(db.session, eval_set_id, rater)
    return render_template(
        "scoring/set_detail.html",
        eval_set=eval_set,
        rows=rows,
        submitted=set_is_submitted(db.session, eval_set_id, rater),
        other_rater="khoi" if rater == "hau" else "hau",
        error=error,
    ), status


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


def _draft_key(eval_set_id, submission_id):
    return json.dumps([eval_set_id, submission_id], ensure_ascii=True)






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
    rater = session["scoring_rater"]
    current = effective_records(
        db.session, eval_set_id, rater
    ).get(submission_id)
    key = _draft_key(eval_set_id, submission_id)
    drafts = session.get("scoring_drafts", {})
    opened = current is not None or key in drafts
    values = saved_form(db.session, current)
    if current is None:
        values["freeNotes"] = drafts.get(key, "")
        values["raterExperience"] = previous_experience(db.session, rater)
    error = None
    status = 200

    if request.method == "POST":
        action = request.form.get("action")
        if action == "open":
            drafts = dict(drafts)
            drafts[key] = request.form.get("freeNotes", "")
            session["scoring_drafts"] = drafts
            return redirect(url_for(
                "scoring.score_submission",
                eval_set_id=eval_set_id,
                submission_id=submission_id,
            ))
        if action not in ("save", "next"):
            abort(400, description="Thao tác không hợp lệ.")
        if not opened:
            abort(409, description="Cần lưu nhận xét và mở barem trước.")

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
            drafts = dict(drafts)
            drafts.pop(key, None)
            session["scoring_drafts"] = drafts
            if action == "next":
                identifiers = shuffled_submission_ids(
                    db.session, eval_set_id, rater
                )
                position = identifiers.index(submission_id) + 1
                if position == len(identifiers):
                    return redirect(url_for(
                        "scoring.set_detail", eval_set_id=eval_set_id
                    ))
                submission_id = identifiers[position]
            return redirect(url_for(
                "scoring.score_submission",
                eval_set_id=eval_set_id,
                submission_id=submission_id,
            ))

    return render_template(
        "scoring/score.html",
        eval_set=eval_set,
        submission=submission,
        problem=problem,
        highlighted=highlighted_code(submission.code, submission.originalLanguage),
        mixed_indent=mixed_indentation(submission.code),
        line_numbers=range(1, submission.code.count("\n") + 2),
        rubric=RUBRIC,
        highlight_css=FORMATTER.get_style_defs(".source-code"),
        opened=opened,
        values=values,
        submitted=current is not None and current[0].submittedAt is not None,
        error=error,
    ), status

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
