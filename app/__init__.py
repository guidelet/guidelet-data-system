import logging

from flask import Flask, jsonify
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from .config import load_config
from .extensions import db, migrate
from .labeling.gold_sampler import evalset_cli
from .labeling.mixed_cli import sample_gold_mixed
from .scoring.audit_cli import scoring_audit_indentation
from .scoring.auth import scoring_cli
from .scoring.calibration_review import load_calibration_proposal
from .scoring.routes import scoring
from .scoring.rubric_cli import rubric_cli
from .seeding.seed_loader import seed_cli
from .warehouse.judge_export.cli import export_judge_bundle, export_testgen_codenet
from .warehouse.loader import warehouse_cli
from .warehouse.normalization_cli import normalize_doubled_lf
from .warehouse.openr1.cli import check_openr1, load_openr1

log = logging.getLogger(__name__)


def create_app(overrides: dict | None = None) -> Flask:
    app = Flask(__name__, static_folder="scoring/static", static_url_path="/static")
    app.config.from_mapping(load_config())
    if overrides:
        app.config.from_mapping(overrides)

    db.init_app(app)
    migrate.init_app(app, db)

    from . import models  # noqa: F401  — để Alembic phát hiện bảng

    app.cli.add_command(seed_cli)
    app.cli.add_command(warehouse_cli)
    warehouse_cli.add_command(load_openr1)
    warehouse_cli.add_command(check_openr1)
    warehouse_cli.add_command(normalize_doubled_lf)
    warehouse_cli.add_command(export_judge_bundle)
    warehouse_cli.add_command(export_testgen_codenet)
    app.cli.add_command(evalset_cli)
    evalset_cli.add_command(sample_gold_mixed)
    app.cli.add_command(scoring_cli)
    scoring_cli.add_command(load_calibration_proposal)
    app.cli.add_command(rubric_cli)
    app.cli.add_command(scoring_audit_indentation)
    app.register_blueprint(scoring)

    @app.get("/healthz")
    def healthz():
        try:
            db.session.execute(text("SELECT 1"))
        except SQLAlchemyError:
            log.exception("healthz: không kết nối được DB")
            return jsonify(status="error", db="unreachable"), 503
        return jsonify(status="ok", db="ok")

    return app
