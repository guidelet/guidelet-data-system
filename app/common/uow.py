"""Transaction ownership without creating or replacing the caller's session."""

from types import TracebackType
from typing import Self

from sqlalchemy.orm import Session


class UnitOfWork:
    """Own a transaction, a savepoint, or the current request transaction.

    Request mode preserves SQLAlchemy's autobegin (reads may precede writes).
    Explicit and nested modes preserve existing ingestion batch/savepoint limits.
    """

    def __init__(self, session: Session, *, mode: str = "transaction") -> None:
        if mode not in {"transaction", "nested", "request"}:
            raise ValueError(f"Unknown transaction mode: {mode}")
        self.session = session
        self.mode = mode
        self._transaction = None

    def __enter__(self) -> Self:
        if self.mode != "request":
            self._transaction = (
                self.session.begin_nested()
                if self.mode == "nested" else self.session.begin()
            )
            self._transaction.__enter__()
        return self

    def __exit__(
        self, kind: type[BaseException] | None,
        error: BaseException | None, traceback: TracebackType | None,
    ) -> bool | None:
        if self._transaction is not None:
            return self._transaction.__exit__(kind, error, traceback)
        if kind is not None:
            self.session.rollback()
        else:
            try:
                self.session.commit()
            except BaseException:
                self.session.rollback()
                raise
        return False
