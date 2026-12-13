"""PostgreSQL outbox and inbox shared by the domain services."""

from datetime import datetime, timezone

from sqlalchemy import JSON, DateTime, Index, String
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class EventStoreBase(DeclarativeBase):
    pass


class OutboxEvent(EventStoreBase):
    __tablename__ = "event_outbox"
    __table_args__ = (Index("ix_event_outbox_pending", "published_at", "id"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(36), unique=True)
    topic: Mapped[str] = mapped_column(String(80))
    key: Mapped[str] = mapped_column(String(100))
    body: Mapped[dict] = mapped_column(JSON)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class InboxEvent(EventStoreBase):
    __tablename__ = "event_inbox"

    consumer: Mapped[str] = mapped_column(String(80), primary_key=True)
    event_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    processed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


def claim_event(session, consumer, event_id):
    insert = postgres_insert if session.bind.dialect.name == "postgresql" else sqlite_insert
    stmt = (insert(InboxEvent)
            .values(consumer=consumer, event_id=event_id, processed_at=datetime.now(timezone.utc))
            .on_conflict_do_nothing()
            .returning(InboxEvent.event_id))
    return session.scalar(stmt) is not None
