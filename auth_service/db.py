import logging
import time
from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from auth_service.models import Base

log = logging.getLogger("auth.db")


class AuthDatabase:
    def __init__(self, url: str):
        kwargs: dict[str, object] = {"future": True}
        if url.startswith("sqlite"):
            kwargs.update(connect_args={"check_same_thread": False}, poolclass=StaticPool)
        else:
            kwargs.update(pool_pre_ping=True)
        self.engine = create_engine(url, **kwargs)
        self._factory = sessionmaker(bind=self.engine, expire_on_commit=False)

    def create_schema(self, retries: int = 30, delay: float = 2.0) -> None:
        for attempt in range(1, retries + 1):
            try:
                Base.metadata.create_all(self.engine)
                return
            except OperationalError:
                if attempt == retries:
                    raise
                log.warning("auth_db недоступна, попытка %s/%s", attempt, retries)
                time.sleep(delay)

    @contextmanager
    def session(self) -> Iterator[Session]:
        s = self._factory()
        try:
            yield s
            s.commit()
        except Exception:
            s.rollback()
            raise
        finally:
            s.close()
