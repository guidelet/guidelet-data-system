from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import delete
from sqlalchemy.orm import Session
from werkzeug.security import generate_password_hash

from app.extensions import db
from app.models.eval import EvalSet, EvalSetMember
from app.models.types import (
    DataTier,
    EvalSetRole,
    Language,
    License,
    SourcePlatform,
)
from app.models.warehouse import Learner, Problem, Submission
from app.scoring import routes as scoring_routes
from app.seeding.seed_loader import load_seed

ROOT = Path(__file__).resolve().parents[2]
SEEDS = ROOT / "seeds"


@pytest.fixture
def legacy_v11_score(monkeypatch):
    """Construct historical test data, then restore the real current rubric."""
    from app.scoring.service import RUBRIC, save_score

    def create(session, eval_set_id, submission_id, rater_id, form):
        with monkeypatch.context() as previous:
            previous.setitem(RUBRIC, "rubricConfigId", "v1.1")
            return save_score(session, eval_set_id, submission_id, rater_id, form)

    return create


@pytest.fixture
def indentation_audit_data(app):
    """Committed, isolated test corpus visible to a fresh READ ONLY transaction."""
    prefix = f"audit-{uuid4().hex}"
    set_id, empty_id = prefix + "-set", prefix + "-empty"
    identifiers = [f"{prefix}-{i:02d}" for i in range(15)]
    outside_id = prefix + "-outside"
    with Session(db.engine) as setup:
        setup.add_all([
            Problem(id=prefix, title="Audit test", statement="<p>Task</p>",
                    sourcePlatform=SourcePlatform.DIRECT, sourceId=prefix,
                    license=License.MIT, tier=DataTier.CURATED),
            Learner(id=prefix, source=SourcePlatform.DIRECT, sourceUserId=prefix),
            *[EvalSet(id=identifier, role=EvalSetRole.GOLD, randomSeed=1,
                      scriptGitSha="test", manifest={}) for identifier in (set_id, empty_id)],
        ])
        setup.flush()
        codes = {}
        for index, identifier in enumerate([*identifiers, outside_id]):
            if index < 12:
                language = Language.CPP
                code = 'int main() {\n    f();\n  wrong();\n}\n'
                if index == 0:
                    code = 'int main() {\n    f(); // ??? \ufffd\n  wrong();\n  another();\n}\n'
            elif index == 12:
                language = Language.CPP
                code = 'void f() {\n    f();\n}\nvoid g() {\n    g();\n}\nvoid h() {\n   h();\n}\nvoid i() {\n    i();\n}\n'
            elif index == 13:
                language = Language.JAVA
                code = 'class A {\n \tint x;\n}\n'
            else:
                language = Language.PYTHON
                code = 's = "??\ufffd"\n' if index == 14 else '# ?? \ufffd\ns = "??\ufffd"\n'
            codes[identifier] = code
            setup.add(Submission(
                id=identifier, learnerId=prefix, problemId=prefix,
                source=SourcePlatform.DIRECT, sourceSubmissionId=identifier,
                originalLanguage=language, code=code,
            ))
            setup.flush()
            if index < 15:
                setup.add(EvalSetMember(
                    evalSetId=set_id, submissionId=identifier,
                    langGroup={Language.CPP: "C_CPP", Language.JAVA: "JAVA", Language.PYTHON: "PYTHON"}[language],
                    statusGroup="AC", codeSizeTercile=1, errorPosition="T1",
                ))
        setup.commit()
    try:
        yield SimpleNamespace(set_id=set_id, empty_id=empty_id,
                              identifiers=identifiers, outside_id=outside_id, codes=codes)
    finally:
        db.session.remove()
        with Session(db.engine) as cleanup:
            cleanup.execute(delete(EvalSet).where(EvalSet.id.in_([set_id, empty_id])))
            cleanup.execute(delete(Submission).where(Submission.id.in_(codes)))
            cleanup.execute(delete(Learner).where(Learner.id == prefix))
            cleanup.execute(delete(Problem).where(Problem.id == prefix))
            cleanup.commit()


@pytest.fixture
def problem_queue(web):
    """Several languages and problems inserted out of scoring order."""
    first = web.session.get(Submission, web.identifiers[0])
    problem = web.session.get(Problem, first.problemId)
    second_id = problem.id + "-z"
    web.session.add(Problem(
        id=second_id, title="Second problem", statement="<p>Second</p>",
        sourcePlatform=SourcePlatform.DIRECT, sourceId=second_id,
        license=License.MIT, tier=DataTier.CURATED,
    ))
    web.session.flush()
    extra = []
    for suffix, language, problem_id in [
        ("zz-c", Language.C, problem.id),
        ("aa-c", Language.C, problem.id),
        ("java", Language.JAVA, problem.id),
        ("second-cpp", Language.CPP, second_id),
    ]:
        identifier = web.set_id + suffix
        extra.append(identifier)
        web.session.add(Submission(
            id=identifier, learnerId=first.learnerId, problemId=problem_id,
            source=SourcePlatform.DIRECT, sourceSubmissionId=identifier,
            originalLanguage=language, code="int x;\nint y;\n",
        ))
        web.session.flush()
        web.session.add(EvalSetMember(
            evalSetId=web.set_id, submissionId=identifier,
            langGroup="JAVA" if language == Language.JAVA else "C_CPP",
            statusGroup="AC", codeSizeTercile=1, errorPosition="T1",
        ))
    web.session.commit()
    return SimpleNamespace(
        web=web, expected=[extra[1], extra[0], extra[2], *web.identifiers, extra[3]],
        first_problem=problem.id, second_problem=second_id,
    )


@pytest.fixture
def web(app, monkeypatch, transaction_connection):
    users = {
        name: generate_password_hash(
            f"test-{name}", method="pbkdf2:sha256:1000"
        )
        for name in ("hau", "khoi")
    }
    monkeypatch.setitem(app.config, "SCORER_USERS", users)

    connection = transaction_connection
    session = Session(
        bind=connection,
        join_transaction_mode="create_savepoint",
    )
    monkeypatch.setattr(
        scoring_routes, "db", SimpleNamespace(session=session)
    )
    try:
        load_seed(session, ROOT / "seeds")
        prefix = f"web-{uuid4().hex}"
        problem_id = f"{prefix}-problem"
        learner_id = f"{prefix}-learner"
        gold_id = f"{prefix}-gold"
        set_id = f"{prefix}-cal"
        identifiers = [f"{prefix}-sub-{number}" for number in range(2)]
        with session.begin():
            session.add_all([
                Problem(
                    id=problem_id,
                    title="Web scoring problem",
                    statement="<script>alert('statement')</script><p>Task</p>",
                    sourcePlatform=SourcePlatform.DIRECT,
                    sourceId=problem_id,
                    license=License.MIT,
                    tier=DataTier.CURATED,
                ),
                Learner(
                    id=learner_id,
                    source=SourcePlatform.DIRECT,
                    sourceUserId=learner_id,
                ),
                EvalSet(
                    id=gold_id,
                    role=EvalSetRole.GOLD,
                    randomSeed=1,
                    scriptGitSha="test",
                    manifest={},
                ),
            ])
            session.flush()
            session.add(EvalSet(
                id=set_id,
                role=EvalSetRole.CALA,
                parentSetId=gold_id,
                randomSeed=1,
                scriptGitSha="test",
                manifest={},
            ))
            session.add_all([
                Submission(
                    id=identifier,
                    learnerId=learner_id,
                    problemId=problem_id,
                    source=SourcePlatform.DIRECT,
                    sourceSubmissionId=identifier,
                    originalLanguage=Language.PYTHON,
                    code="x = 1\n    print(x)\n",
                    sourceStatus="PRIVATE_VERDICT_MARKER",
                )
                for identifier in identifiers
            ])
            session.flush()
            session.add_all([
                EvalSetMember(
                    evalSetId=set_id,
                    submissionId=identifier,
                    langGroup="PYTHON",
                    statusGroup="AC",
                    codeSizeTercile=1,
                    errorPosition="T1",
                )
                for identifier in identifiers
            ])
        yield SimpleNamespace(
            app=app,
            client=app.test_client(),
            session=session,
            set_id=set_id,
            identifiers=identifiers,
            users=users,
        )
    finally:
        session.close()



@pytest.fixture
def scoring_data(db_session):
    with Session(
        bind=db_session.connection(),
        join_transaction_mode="create_savepoint",
    ) as seed_session:
        load_seed(seed_session, SEEDS)

    db_session.add_all([
        Problem(
            id="scoring-problem",
            title="Scoring test",
            statement="<p>Test statement</p>",
            sourcePlatform=SourcePlatform.DIRECT,
            sourceId="scoring-problem",
            license=License.MIT,
            tier=DataTier.CURATED,
        ),
        Learner(
            id="scoring-learner",
            source=SourcePlatform.DIRECT,
            sourceUserId="scoring-learner",
        ),
        EvalSet(
            id="scoring-gold",
            role=EvalSetRole.GOLD,
            randomSeed=1,
            scriptGitSha="test",
            manifest={},
        ),
    ])
    db_session.flush()
    db_session.add(EvalSet(
        id="scoring-cal-a",
        role=EvalSetRole.CALA,
        parentSetId="scoring-gold",
        randomSeed=1,
        scriptGitSha="test",
        manifest={},
    ))
    identifiers = [f"scoring-sub-{number:02d}" for number in range(12)]
    db_session.add_all([
        Submission(
            id=identifier,
            learnerId="scoring-learner",
            problemId="scoring-problem",
            source=SourcePlatform.DIRECT,
            sourceSubmissionId=identifier,
            originalLanguage=Language.PYTHON,
            code="a = 1\nb = 2\nc = 3\nprint(a + b + c)\n",
        )
        for identifier in identifiers
    ])
    db_session.flush()
    db_session.add_all([
        EvalSetMember(
            evalSetId="scoring-cal-a",
            submissionId=identifier,
            langGroup="PYTHON",
            statusGroup="AC",
            codeSizeTercile=1,
            errorPosition="T1",
        )
        for identifier in identifiers
    ])
    db_session.flush()
    return "scoring-cal-a", identifiers



@pytest.fixture(autouse=True)
def historical_checklist_contract(request, monkeypatch):
    """Construct historical v1.3 cases; v1.4 tests exercise real current defaults.

    Preserve all historical assertions and schema selectors. Dedicated rubric_v14
    tests opt out of both version and selector patches, including browser tests.
    """
    if request.node.get_closest_marker('rubric_v14'):
        return
    from app.scoring.service import RUBRIC
    monkeypatch.setitem(RUBRIC, 'rubricConfigId', 'v1.3')
    if request.node.get_closest_marker("conditions"):
        return
    from importlib import import_module
    service = import_module("app.scoring.service")
    monkeypatch.setattr(service, "uses_conditions", lambda current: False)
    monkeypatch.setattr(scoring_routes, "uses_conditions", lambda current: False)
