"""Deliver events through Kafka with a transactional outbox and inbox."""

import base64
import json
import logging
import os
import threading
import uuid
from dataclasses import asdict
from datetime import datetime, timezone

from kafka import KafkaConsumer, KafkaProducer, TopicPartition
from kafka.structs import OffsetAndMetadata
from sqlalchemy import select

from app.clients.event_store import OutboxEvent, claim_event
from app.clients.events import Event, TOPICS, _plain
from app.shared.tracing import operation_id

log = logging.getLogger("ratemon.kafka")

PRODUCERS = {
    "IndicatorValueRecorded": "market-data-service",
    "PeriodMetricsCalculated": "financial-metrics-service",
    "RateProposalSubmitted": "rate-policy-service",
    "RateProposalDecided": "rate-policy-service",
    "ProductRateChanged": "rate-policy-service",
    "ImpactScenarioCalculated": "impact-analysis-service",
}
KEY_FIELDS = {
    "IndicatorValueRecorded": "indicator_code",
    "PeriodMetricsCalculated": "period_id",
    "RateProposalSubmitted": "proposal_id",
    "RateProposalDecided": "proposal_id",
    "ProductRateChanged": "product_id",
    "ImpactScenarioCalculated": "scenario_id",
}


def serialize(body):
    return json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")


def deserialize(value, topic, key):
    body = json.loads(value.decode("utf-8"))
    version = body.pop("event_version", None) if isinstance(body, dict) else None
    if type(version) is not int or version != 1:
        raise ValueError("Unsupported event version")
    if body.pop("topic", topic) != topic or body.pop("key", key) != key:
        raise ValueError("Envelope does not match Kafka record")
    event_type = body["event_type"]
    if TOPICS.get(event_type) != topic or PRODUCERS.get(event_type) != body["producer"]:
        raise ValueError("Unexpected event type or producer")
    if not key or not isinstance(body["payload"], dict):
        raise ValueError("Invalid Kafka key or payload")
    if body["payload"].get(KEY_FIELDS[event_type]) != key:
        raise ValueError("Payload does not match Kafka key")
    body["event_id"] = str(uuid.UUID(body["event_id"]))
    if datetime.fromisoformat(body["occurred_at"]).utcoffset() is None:
        raise ValueError("Event timestamp must include an offset")
    return Event(topic=topic, key=key, **body)


class KafkaEventBus:
    def __init__(self, databases):
        self.broker = os.getenv("KAFKA_BOOTSTRAP", "kafka:9092")
        self.databases = databases
        self.handlers = {}
        self.producer = None
        self.lock = threading.Lock()
        self.stopping = threading.Event()
        self.threads = []

    def subscribe(self, event_type, consumer, handler):
        self.handlers.setdefault(consumer, {})[event_type] = handler

    def stage(self, session, event_type, key, producer, payload):
        event = Event(event_type, TOPICS[event_type], str(key), producer,
                      {name: _plain(value) for name, value in payload.items()})
        body = asdict(event)
        del body["topic"], body["key"]
        body["event_version"] = 1
        serialize(body)
        session.add(OutboxEvent(event_id=event.event_id, topic=event.topic, key=event.key, body=body))
        log.info("staged %s event_id=%s key=%s request_id=%s", event_type, event.event_id, event.key,
                 operation_id.get())
        return event

    def recent(self, limit):
        events = []
        for db in self.databases.values():
            with db.session() as session:
                rows = session.scalars(select(OutboxEvent).where(OutboxEvent.published_at.is_not(None))
                                       .order_by(OutboxEvent.published_at.desc()).limit(limit))
                events.extend((row.published_at, dict(row.body, topic=row.topic, key=row.key)) for row in rows)
        return [body for _, body in sorted(events, key=lambda item: item[0], reverse=True)[:limit]]

    def send(self, topic, key, body):
        with self.lock:
            if self.producer is None:
                self.producer = KafkaProducer(
                    bootstrap_servers=self.broker, acks="all", retries=2, max_in_flight_requests_per_connection=1,
                    max_block_ms=4000, request_timeout_ms=5000, api_version_auto_timeout_ms=3000,
                )
            producer = self.producer
        return producer.send(topic, key=key.encode("utf-8"), value=serialize(body)).get(timeout=8)

    def start(self, name, group):
        db = self.databases[name]
        targets = [(self.publish_pending, (db,))]
        if handlers := self.handlers.get(group):
            targets.append((self.consume, (db, group, handlers)))
        for target, args in targets:
            thread = threading.Thread(target=target, args=args, daemon=True, name=target.__name__)
            thread.start()
            self.threads.append(thread)

    def close(self):
        self.stopping.set()
        for thread in self.threads:
            thread.join(timeout=12)
        if self.producer:
            self.producer.close(timeout=2)

    def publish_pending(self, db):
        while not self.stopping.is_set():
            try:
                with db.session() as session:
                    row = session.scalar(select(OutboxEvent).where(OutboxEvent.published_at.is_(None))
                                         .order_by(OutboxEvent.id).limit(1).with_for_update())
                    if row is not None:
                        result = self.send(row.topic, row.key, row.body)
                        row.published_at = datetime.now(timezone.utc)
                        log.info("published %s event_id=%s topic=%s partition=%s offset=%s",
                                 row.body["event_type"], row.event_id, result.topic, result.partition, result.offset)
                if row is None:
                    self.stopping.wait(0.25)
            except Exception:
                log.exception("outbox delivery failed database=%s", db.name)
                self.stopping.wait(2)

    @staticmethod
    def process(db, group, handler, event):
        with db.event_transaction() as session:
            if not claim_event(session, group, event.event_id):
                log.info("duplicate ignored group=%s event_id=%s", group, event.event_id)
                return
            trace = operation_id.set(event.event_id)
            try:
                handler(event)
            finally:
                operation_id.reset(trace)
        log.info("processed %s group=%s event_id=%s", event.event_type, group, event.event_id)

    def deliver(self, db, group, handlers, msg):
        for attempt in range(1, 4):
            try:
                event = deserialize(msg.value, msg.topic, msg.key.decode("utf-8") if msg.key else None)
                if handler := handlers.get(event.event_type):
                    self.process(db, group, handler, event)
                return True
            except Exception as exc:
                log.exception("consumer failed group=%s topic=%s offset=%s attempt=%s",
                              group, msg.topic, msg.offset, attempt)
                if attempt == 3:
                    self.send(msg.topic + ".dlq", f"{group}:{msg.partition}:{msg.offset}", {
                        "group": group, "topic": msg.topic, "partition": msg.partition, "offset": msg.offset,
                        "error": type(exc).__name__,
                        "key_b64": base64.b64encode(msg.key or b"").decode("ascii"),
                        "value_b64": base64.b64encode(msg.value or b"").decode("ascii"),
                    })
                    log.warning("sent to DLQ group=%s topic=%s offset=%s", group, msg.topic, msg.offset)
                elif self.stopping.wait(0.5 * 2 ** (attempt - 1)):
                    return False
        return True

    def consume(self, db, group, handlers):
        topics = sorted({TOPICS[event_type] for event_type in handlers})
        while not self.stopping.is_set():
            consumer = None
            try:
                consumer = KafkaConsumer(
                    *topics, bootstrap_servers=self.broker, group_id=group, enable_auto_commit=False,
                    auto_offset_reset="earliest", max_poll_records=1, api_version_auto_timeout_ms=3000,
                )
                while not self.stopping.is_set():
                    records = consumer.poll(timeout_ms=500, max_records=1)
                    for messages in records.values():
                        for msg in messages:
                            if self.deliver(db, group, handlers, msg):
                                consumer.commit({TopicPartition(msg.topic, msg.partition):
                                                 OffsetAndMetadata(msg.offset + 1, "", -1)})
            except Exception:
                log.exception("consumer disconnected group=%s", group)
                self.stopping.wait(2)
            finally:
                if consumer is not None:
                    consumer.close(autocommit=False)
