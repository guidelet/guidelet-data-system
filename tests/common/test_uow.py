"""Transaction ownership against PostgreSQL, including failed commits."""

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.common.uow import UnitOfWork
from app.models.types import SourcePlatform
from app.models.warehouse import Learner


def learner(identifier):
    return Learner(id=identifier, source=SourcePlatform.DIRECT, sourceUserId=identifier)


def test_explicit_commit_and_rollback(transaction_connection):
    with Session(bind=transaction_connection, join_transaction_mode="create_savepoint") as session:
        with UnitOfWork(session):
            session.add(learner("uow-committed"))
        assert transaction_connection.scalar(
            select(Learner.id).where(Learner.id == "uow-committed")
        ) == "uow-committed"
        with pytest.raises(ValueError, match="original failure"):
            with UnitOfWork(session):
                session.add(learner("uow-rolled-back"))
                session.flush()
                raise ValueError("original failure")
        assert transaction_connection.scalar(
            select(Learner.id).where(Learner.id == "uow-rolled-back")
        ) is None


def test_nested_failure_preserves_outer_work(transaction_connection):
    with Session(bind=transaction_connection, join_transaction_mode="create_savepoint") as session:
        session.add(learner("uow-outer"))
        session.flush()
        with pytest.raises(ValueError):
            with UnitOfWork(session, mode="nested"):
                session.add(learner("uow-inner"))
                session.flush()
                raise ValueError("reject nested changes")
        assert session.get(Learner, "uow-outer") is not None
        assert session.get(Learner, "uow-inner") is None
        session.rollback()


def test_failed_request_commit_leaves_session_usable(transaction_connection):
    with Session(bind=transaction_connection, join_transaction_mode="create_savepoint") as session:
        with UnitOfWork(session, mode="request"):
            session.add(learner("uow-request"))
        with pytest.raises(IntegrityError):
            with UnitOfWork(session, mode="request"):
                session.add(learner("uow-request"))
        assert session.get(Learner, "uow-request").sourceUserId == "uow-request"


def test_invalid_mode_is_rejected():
    with pytest.raises(ValueError, match="Unknown transaction mode"):
        UnitOfWork(None, mode="invalid")
