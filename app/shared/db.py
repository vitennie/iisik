from contextlib import contextmanager
from contextvars import ContextVar
from typing import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool


class ServiceDatabase:
    def __init__(self, name: str, url: str, base: type[DeclarativeBase], echo: bool = False):
        self.name = name
        self.base = base
        kwargs: dict[str, object] = {"echo": echo, "future": True}
        if url.startswith("sqlite"):
            kwargs.update(connect_args={"check_same_thread": False}, poolclass=StaticPool)
        else:
            kwargs.update(pool_pre_ping=True)
        self.engine = create_engine(url, **kwargs)
        self._session_factory = sessionmaker(bind=self.engine, expire_on_commit=False)
        self._transaction = ContextVar(f"{name}_transaction", default=None)

    def create_schema(self) -> None:
        self.base.metadata.create_all(self.engine)

    def drop_schema(self) -> None:
        self.base.metadata.drop_all(self.engine)

    @contextmanager
    def session(self) -> Iterator[Session]:
        active = self._transaction.get()
        if active is not None:
            yield active
            active.flush()
            return
        session = self._session_factory()
        try:
            yield session
            session.commit()
            for callback, args in session.info.pop("after_commit", ()):
                callback(*args)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @contextmanager
    def event_transaction(self) -> Iterator[Session]:
        with self.session() as session:
            token = self._transaction.set(session)
            try:
                yield session
            finally:
                self._transaction.reset(token)
