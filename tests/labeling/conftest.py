import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session


@pytest.fixture
def evalset_session(app, transaction_connection):
    connection = transaction_connection
    connection.execute(text("TRUNCATE eval_set, problem, learner, submission CASCADE"))
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()


