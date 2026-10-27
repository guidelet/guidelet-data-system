from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session
from werkzeug.security import generate_password_hash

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

