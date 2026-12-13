from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.clients.event_store import EventStoreBase, InboxEvent, OutboxEvent
from app.clients.kafka_bus import KafkaEventBus, deserialize, serialize
from app.shared.security import SYSTEM_ACTOR


def test_outbox_roundtrip(fresh):
    db = fresh.dbs["market_data"]
    EventStoreBase.metadata.create_all(db.engine)
    service = fresh.services["market_data"]
    service.events = KafkaEventBus({"market_data": db})
    result = service.record_value(SYSTEM_ACTOR, "REFINANCING_RATE", date(2026, 7, 5), Decimal("8.5000"))
    with db.session() as session:
        row = session.scalars(select(OutboxEvent)).one()
        assert row.published_at is None
        event = deserialize(serialize(row.body), row.topic, row.key)
        assert event.payload["value"] == str(result.value)
        assert event.payload["value_date"] == "2026-07-05"
        with pytest.raises(ValueError, match="Unsupported event version"):
            deserialize(serialize(dict(row.body, event_version=2)), row.topic, row.key)


def test_consumer_commit_and_duplicate_protection(fresh):
    db = fresh.dbs["market_data"]
    EventStoreBase.metadata.create_all(db.engine)
    bus = KafkaEventBus({"market_data": db})
    service = fresh.services["market_data"]
    service.events = bus
    service.record_value(SYSTEM_ACTOR, "REFINANCING_RATE", date(2026, 7, 5), Decimal("8.5"))
    with db.session() as session:
        row = session.scalars(select(OutboxEvent)).one()
        event = deserialize(serialize(row.body), row.topic, row.key)

    calls = []

    def handler(message):
        calls.append(message.event_id)
        service.record_value(SYSTEM_ACTOR, "REFINANCING_RATE", date(2026, 7, 6), Decimal("8"))
        if len(calls) == 1:
            raise RuntimeError("fail after writing inside the transaction")

    with pytest.raises(RuntimeError):
        bus.process(db, "test-group", handler, event)
    with db.session() as session:
        assert session.scalar(select(func.count()).select_from(InboxEvent)) == 0
        assert session.scalar(select(func.count()).select_from(OutboxEvent)) == 1
    assert service.get_latest_value("REFINANCING_RATE", date(2026, 7, 6)).value == Decimal("8.5000")

    bus.process(db, "test-group", handler, event)
    bus.process(db, "test-group", handler, event)
    assert calls == [event.event_id, event.event_id]
    assert service.get_latest_value("REFINANCING_RATE", date(2026, 7, 6)).value == Decimal("8.0000")
