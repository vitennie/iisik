from __future__ import annotations

import logging
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Callable, Optional, Protocol

log = logging.getLogger("ratemon.events")

TOPICS = {
    "IndicatorValueRecorded": "market.indicator-values",
    "PeriodMetricsCalculated": "finance.period-metrics",
    "RateProposalSubmitted": "ratepolicy.proposals",
    "RateProposalDecided": "ratepolicy.proposals",
    "ProductRateChanged": "ratepolicy.rates",
    "ImpactScenarioCalculated": "analysis.scenarios",
}


def _plain(value):
    if isinstance(value, (Decimal, uuid.UUID, date, datetime)):
        return str(value)
    if hasattr(value, "value") and isinstance(getattr(value, "value"), str):
        return value.value
    return value


@dataclass(frozen=True)
class Event:
    event_type: str
    topic: str
    key: str
    producer: str
    payload: dict
    event_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    occurred_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds"))


class EventPublisher(Protocol):
    def publish(self, event_type: str, key, producer: str, payload: dict) -> Event: ...


Handler = Callable[[Event], None]


def publish_on_commit(publisher, session, event_type, key, producer, payload):
    """Persist Kafka events in the transaction and dispatch local events after commit."""
    args = (event_type, key, producer, payload)
    if hasattr(publisher, "stage"):
        publisher.stage(session, *args)
    else:
        session.info.setdefault("after_commit", []).append((publisher.publish, args))


class InMemoryEventBus(EventPublisher):
    def __init__(self, history: int = 200):
        self._handlers: dict[str, list[tuple[str, Handler]]] = {}
        self._processed: set[tuple[str, str]] = set()
        self.journal: deque[dict] = deque(maxlen=history)
        self.paused = False

    def subscribe(self, event_type: str, consumer: str, handler: Handler) -> None:
        self._handlers.setdefault(event_type, []).append((consumer, handler))

    def publish(self, event_type: str, key, producer: str, payload: dict) -> Event:
        event = Event(event_type=event_type, topic=TOPICS[event_type], key=str(key), producer=producer,
                      payload={k: _plain(v) for k, v in payload.items()})
        deliveries = []
        if not self.paused:
            for consumer, handler in self._handlers.get(event_type, []):
                marker = (consumer, event.event_id)
                if marker in self._processed:
                    continue
                try:
                    handler(event)
                    self._processed.add(marker)
                    deliveries.append({"consumer": consumer, "status": "OK"})
                except Exception as exc:
                    log.exception("Ошибка обработки %s в %s", event_type, consumer)
                    deliveries.append({"consumer": consumer, "status": f"ERROR: {exc}"})
        self.journal.appendleft({"event_id": event.event_id, "event_type": event_type, "topic": event.topic,
                                 "key": event.key, "producer": producer, "occurred_at": event.occurred_at,
                                 "payload": event.payload, "deliveries": deliveries})
        log.info("event %s -> %s (%s)", event_type, event.topic, ", ".join(d["consumer"] for d in deliveries))
        return event


class NullPublisher(EventPublisher):
    def __init__(self):
        self.events: list[Event] = []

    def publish(self, event_type: str, key, producer: str, payload: dict) -> Event:
        e = Event(event_type=event_type, topic=TOPICS[event_type], key=str(key), producer=producer,
                  payload={k: _plain(v) for k, v in payload.items()})
        self.events.append(e)
        return e
