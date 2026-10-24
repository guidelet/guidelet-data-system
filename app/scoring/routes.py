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
from sqlalchemy import func, select
from werkzeug.security import check_password_hash

from app.extensions import db
from app.models.calibration import CalibrationRecord
from app.models.eval import EvalSet, EvalSetMember
from app.models.label import CriterionScore, EvidenceLine, QualityScore
from app.models.warehouse import Problem, Submission
from app.scoring.display import FORMATTER, RUBRIC, highlighted_code, mixed_indentation
from app.scoring.export import (
    ExportForbidden,
    export_scores_csv,
    set_is_submitted,
)
from app.scoring.service import (
    RATERS,
    ScoringRejected,
    effective_records,
    save_score,
    shuffled_submission_ids,
    submit_set,
)

scoring = Blueprint("scoring", __name__, url_prefix="/score", template_folder="templates")


def _csrf_token():
    if "scoring_csrf" not in session:
        session["scoring_csrf"] = secrets.token_urlsafe(32)
    return session["scoring_csrf"]


@scoring.context_processor
def scoring_context():
    return {
        "csrf_token": _csrf_token,
        "current_rater": session.get("scoring_rater"),
    }


@scoring.before_request
def protect_scoring():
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
def login():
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
def logout():
    session.clear()
    return redirect(url_for("scoring.login"))


def _get_set(eval_set_id):
    eval_set = db.session.get(EvalSet, eval_set_id)
    if eval_set is None:
        abort(404)
    return eval_set


@scoring.get("/")
def index():
    rater = session["scoring_rater"]
    rows = []
    for eval_set in db.session.scalars(
        select(EvalSet).order_by(EvalSet.id)
    ):
        count = db.session.scalar(
            select(func.count())
            .select_from(EvalSetMember)
            .where(EvalSetMember.evalSetId == eval_set.id)
        )
        own = effective_records(db.session, eval_set.id, rater)
        submitted = (
            count > 0
            and len(own) == count
            and all(record.submittedAt is not None for record, _ in own.values())
        )
        rows.append({
            "eval_set": eval_set,
            "count": count,
            "completed": len(own),
            "submitted": submitted,
        })
    return render_template("scoring/index.html", rows=rows)


def _set_detail_page(eval_set, *, error=None, status=200):
    eval_set_id = eval_set.id
    rater = session["scoring_rater"]
    identifiers = shuffled_submission_ids(db.session, eval_set_id, rater)
    own = effective_records(db.session, eval_set_id, rater)
    submissions = {
        submission.id: submission
        for submission in db.session.scalars(
            select(Submission).where(Submission.id.in_(identifiers))
        )
    }
    rows = []
    for number, identifier in enumerate(identifiers, 1):
        current = own.get(identifier)
        rows.append({
            "number": number,
            "submission": submissions[identifier],
            "completed": current is not None,
            "submitted": current is not None and current[0].submittedAt is not None,
        })
    return render_template(
        "scoring/set_detail.html",
        eval_set=eval_set,
        rows=rows,
        submitted=set_is_submitted(db.session, eval_set_id, rater),
        other_rater="khoi" if rater == "hau" else "hau",
        error=error,
    ), status


@scoring.get("/<eval_set_id>/")
def set_detail(eval_set_id):
    return _set_detail_page(_get_set(eval_set_id))


@scoring.post("/<eval_set_id>/submit")
def submit(eval_set_id):
    _get_set(eval_set_id)
    try:
        submit_set(db.session, eval_set_id, session["scoring_rater"])
        db.session.commit()
    except ScoringRejected as rejected:
        db.session.rollback()
        return _set_detail_page(
            _get_set(eval_set_id),
            error=str(rejected),
            status=400,
        )
    return redirect(url_for(
        "scoring.set_detail", eval_set_id=eval_set_id
    ))


@scoring.get("/<eval_set_id>/export/<rater_id>.csv")
def export(eval_set_id, rater_id):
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


def _previous_experience(rater):
    return db.session.scalar(
        select(CalibrationRecord.raterExperience)
        .join(
            QualityScore,
            CalibrationRecord.qualityScoreId == QualityScore.id,
        )
        .where(
            QualityScore.scorerId == rater,
            CalibrationRecord.raterExperience.is_not(None),
        )
        .order_by(QualityScore.scoredAt.desc(), CalibrationRecord.id.desc())
        .limit(1)
    ) or ""


def _saved_form(current):
    if current is None:
        return {}
    record, quality = current
    result = {
        "freeNotes": record.freeNotes or "",
        "questionsAsked": record.questionsAsked or "",
        "uncoveredNotes": record.uncoveredNotes or "",
        "raterExperience": record.raterExperience or "",
    }
    for criterion in db.session.scalars(
        select(CriterionScore).where(
            CriterionScore.qualityScoreId == quality.id
        )
    ):
        if criterion.criterionId == "B4":
            continue
        name = criterion.criterionId
        result[f"{name}_level"] = (
            str(criterion.score)
            if criterion.score is not None
            else criterion.naReason.value
        )
        result[f"{name}_rationale"] = criterion.rationale or ""
        lines = db.session.scalars(
            select(EvidenceLine.lineNumber)
            .where(
                EvidenceLine.qualityScoreId == quality.id,
                EvidenceLine.criterionId == name,
            )
            .order_by(EvidenceLine.lineNumber)
        ).all()
        result[f"{name}_evidence"] = ",".join(str(line) for line in lines)
    return result


@scoring.route(
    "/<eval_set_id>/<submission_id>",
    methods=["GET", "POST"],
)
def score_submission(eval_set_id, submission_id):
    eval_set = _get_set(eval_set_id)
    if db.session.get(EvalSetMember, (eval_set_id, submission_id)) is None:
        abort(404)
    submission = db.session.get(Submission, submission_id)
    problem = db.session.get(Problem, submission.problemId)
    rater = session["scoring_rater"]
    current = effective_records(
        db.session, eval_set_id, rater
    ).get(submission_id)
    key = _draft_key(eval_set_id, submission_id)
    drafts = session.get("scoring_drafts", {})
    opened = current is not None or key in drafts
    values = _saved_form(current)
    if current is None:
        values["freeNotes"] = drafts.get(key, "")
        values["raterExperience"] = _previous_experience(rater)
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
            save_score(
                db.session,
                eval_set_id,
                submission_id,
                rater,
                values,
            )
            db.session.commit()
        except ScoringRejected as rejected:
            db.session.rollback()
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
def original_code(eval_set_id, submission_id):
    _get_set(eval_set_id)
    if db.session.get(EvalSetMember, (eval_set_id, submission_id)) is None:
        abort(404)
    submission = db.session.get(Submission, submission_id)
    response = Response(submission.code.encode("utf-8"), content_type="text/plain; charset=utf-8")
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    return response
