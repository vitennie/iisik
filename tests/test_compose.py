"""End-to-end checks against the running Docker Compose services."""

import base64
import calendar
import json
import os
import time
from contextlib import closing
from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

import httpx
import pytest
from kafka import KafkaConsumer, TopicPartition

from app.clients.kafka_bus import KafkaEventBus, serialize
from tests.conftest import gql, login


pytestmark = pytest.mark.skipif(os.getenv("RATEMON_COMPOSE_TEST") != "1", reason="requires Docker Compose")
AUGUST = "2026-08"
MARKET_TOPIC = "market.indicator-values"
PROPOSALS_TOPIC = "ratepolicy.proposals"


@pytest.fixture
def gateway():
    with httpx.Client(base_url=os.getenv("GRAPHQL_TEST_URL", "http://127.0.0.1:8000"), timeout=25) as http:
        yield http


def call(http, query, token=None, **variables):
    __tracebackhide__ = True
    body = gql(http, query, variables, token=token)
    assert "errors" not in body, body
    return body["data"]


def eventually(probe, timeout=30):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        result = probe()
        if result:
            return result
        time.sleep(0.3)
    pytest.fail("Expected side effect was not observed before the deadline")


def events(http):
    response = http.get("/events", params={"limit": 200})
    response.raise_for_status()
    return response.json()


def event_for(http, kind, key):
    return next((e for e in events(http) if e["event_type"] == kind and e["key"] == key), None)


def test_graphql_queries_all_services(gateway):
    token = login(gateway, "analyst")
    data = call(gateway, """{
      me { login role }
      marketIndicators { code latestValue { date value } }
      products(filter:{activeOnly:false}, sort:{field:CODE}) {
        code benchmark { code } currentRate { id rate } rateHistory { rate } spreadToBenchmark
      }
      reportingPeriods { label bankMetrics { nim calculatedAt } facts(sort:{field:AVG_BALANCE}) { id avgRate } }
      impactScenarios { id status author { login } rateChanges { newRate } results { metric } }
      monitoringRules { id currentValue isViolated }
      alerts { id rule { id } acknowledgedBy { login } }
      alertStatistics { byStatus { status count } }
      proposalStatistics { byStatus { status count } }
      metricsTrend { label nim }
      ratePolicyDashboard { latestPeriod { label } products { spread } }
    }""", token)
    assert data["me"] == {"login": "analyst", "role": "ANALYST"}
    assert len(data["marketIndicators"]) >= 4
    assert all(data[name] for name in ("products", "reportingPeriods", "impactScenarios", "monitoringRules",
                                      "alerts", "metricsTrend"))
    detail = call(gateway, """query($id:ID!, $period:ID!){
      impactScenario(id:$id){ results { metric } }
      portfolioSummary(periodId:$period){ groups { productCount } }
    }""", token, id=data["impactScenarios"][0]["id"],
                  period=call(gateway, "{ reportingPeriods { id } }", token)["reportingPeriods"][0]["id"])
    assert detail["impactScenario"]["results"]
    assert detail["portfolioSummary"]["groups"]


def test_indicator_record_and_cache_invalidation(gateway):
    token = login(gateway, "analyst")
    query = """query($date: Date!) {
      marketIndicator(code:"REFINANCING_RATE"){ latestValue(onDate:$date){ date value } }
    }"""
    rows = call(gateway, """{
      marketIndicator(code:"REFINANCING_RATE") {
        values(from:"2026-01-01",to:"2026-06-24") { date }
      }
    }""", token)["marketIndicator"]["values"]
    used = {r["date"] for r in rows}
    day = next((date(2026, 3, 1) + timedelta(days=offset)).isoformat() for offset in range(90)
               if (date(2026, 3, 1) + timedelta(days=offset)).isoformat() not in used)
    previous = call(gateway, query, token, date=day)
    assert call(gateway, query, token, date=day) == previous
    assert previous["marketIndicator"]["latestValue"]["date"] != day
    result = call(gateway, """mutation($i:RecordIndicatorValueInput!) {
      recordIndicatorValue(input:$i) { date value }
    }""", token, i={"indicatorCode": "REFINANCING_RATE", "date": day, "value": "9.1234"})
    assert result["recordIndicatorValue"]["value"] == "9.1234"
    assert call(gateway, query, token, date=day)["marketIndicator"]["latestValue"] == {"date": day, "value": "9.1234"}
    assert eventually(lambda: next((e for e in events(gateway) if e["event_type"] == "IndicatorValueRecorded"
                                   and e["payload"]["value_date"] == day), None))


def test_load_and_close_period(gateway):
    token = login(gateway, "analyst")
    data = call(gateway, """{
      loan: products(filter:{search:"LOAN_CORP_BYN_WC"}){ id }
      deposit: products(filter:{search:"DEP_RET_BYN_6M"}){ id }
      reportingPeriods { label status }
    }""", token)
    labels = {p["label"] for p in data["reportingPeriods"]}
    first_open = min((p["label"] for p in data["reportingPeriods"] if p["status"] == "OPEN"), default="2026")
    start = next(date(year, month, 1) for year in range(2025, 2000, -1) for month in range(12, 0, -1)
                 if f"{year}-{month:02}" not in labels and f"{year}-{month:02}" < first_open)
    end = start.replace(day=calendar.monthrange(start.year, start.month)[1])
    result = call(gateway, """mutation($i:LoadPeriodFactsInput!){
      loadPeriodFacts(input:$i){ id status facts{ avgRate } }
    }""", token, i={
        "periodLabel": start.strftime("%Y-%m"), "periodStart": start.isoformat(), "periodEnd": end.isoformat(),
        "facts": [{"productId": data[kind][0]["id"], "avgBalance": "10000", "interestAmount": amount,
                   "avgRate": rate, "newVolume": "500"}
                  for kind, amount, rate in (("loan", "50", "6"), ("deposit", "30", "3.6"))],
    })["loadPeriodFacts"]
    assert result["status"] == "OPEN"
    closed = call(gateway, """mutation($id:ID!) {
      closeReportingPeriod(periodId:$id) { status bankMetrics{ nim } }
    }""", token, id=result["id"])["closeReportingPeriod"]
    assert closed["status"] == "CLOSED"
    assert eventually(lambda: event_for(gateway, "PeriodMetricsCalculated", result["id"]))


def test_proposal_and_kafka_consumers(gateway):
    manager = login(gateway, "rate_manager")
    chair = login(gateway, "alco_chair")
    data = call(gateway, """{
      products(filter:{search:"DEP_RET_BYN_6M"}){ id currentRate { rate } rateHistory { effectiveFrom } }
      reportingPeriods { id label }
    }""", manager)
    product = data["products"][0]
    date_after = max(date.today() + timedelta(days=30),
                     max(date.fromisoformat(v["effectiveFrom"]) for v in product["rateHistory"]) + timedelta(days=1))
    rate = str(Decimal(product["currentRate"]["rate"]) - Decimal("0.500"))
    period = next(p["id"] for p in data["reportingPeriods"] if p["label"] == AUGUST)
    proposal_id = call(gateway, """mutation($i:CreateRateProposalInput!) {
      createRateProposal(input:$i){ id }
    }""", manager, i={"productId": product["id"], "proposedRate": rate, "effectiveFrom": date_after.isoformat(),
                      "justification": "Проверка сетевого взаимодействия и расчета изменения ставки"})["createRateProposal"]["id"]
    scenario_id = call(gateway, """mutation($i:RunForecastInput!) {
      runForecastAnalysis(input:$i){ id results { metric } }
    }""", manager, i={"name": "Прогноз для интеграционной проверки", "basePeriodId": period, "horizonMonths": 6,
                      "proposalId": proposal_id, "changes": [{"productId": product["id"], "newRate": rate}]
                      })["runForecastAnalysis"]["id"]

    def proposal_linked():
        result = call(gateway, """query($id:ID!) {
          rateProposal(id:$id){ impactScenario { id } }
        }""", manager, id=proposal_id)["rateProposal"]["impactScenario"]
        return result and result["id"] == scenario_id

    assert eventually(proposal_linked)
    previous_chair_notifications = {row["id"] for row in call(gateway, "{ notifications { id } }", chair)["notifications"]}
    submitted = call(gateway, """mutation($id:ID!) {
      submitRateProposal(proposalId:$id){ status submittedAt }
    }""", manager, id=proposal_id)["submitRateProposal"]
    assert submitted["status"] == "SUBMITTED"

    def chair_notifications():
        return {row["id"] for row in call(gateway, "{ notifications { id eventType } }", chair)["notifications"]
                if row["eventType"] == "RateProposalSubmitted"}

    submitted_event = eventually(lambda: event_for(gateway, "RateProposalSubmitted", proposal_id))
    assert eventually(lambda: any(n for n in chair_notifications() if n not in previous_chair_notifications))
    approved = call(gateway, """mutation($i:DecideRateProposalInput!) {
      decideRateProposal(input:$i){ status decidedAt decisions { decision } }
    }""", chair, i={"proposalId": proposal_id, "decision": "APPROVE", "comment": "Интеграционная проверка"})
    assert approved["decideRateProposal"]["status"] == "APPROVED"
    assert approved["decideRateProposal"]["decisions"] == [{"decision": "APPROVE"}]
    assert eventually(lambda: event_for(gateway, "RateProposalDecided", proposal_id))
    assert eventually(lambda: next((e for e in events(gateway) if e["event_type"] == "ProductRateChanged"
                                   and e["payload"]["proposal_id"] == proposal_id), None))
    assert eventually(lambda: call(gateway, "query($id:ID!){ impactScenario(id:$id){ status } }",
                                  manager, id=scenario_id)["impactScenario"]["status"] == "OUTDATED")

    before = chair_notifications()
    bus = KafkaEventBus({})
    try:
        with closing(KafkaConsumer(bootstrap_servers=os.environ["KAFKA_BOOTSTRAP"], group_id="monitoring-service",
                                   enable_auto_commit=False)) as offsets:
            body = {k: v for k, v in submitted_event.items() if k not in ("key", "topic")}
            record = bus.send(PROPOSALS_TOPIC, submitted_event["key"], body)
            partition = TopicPartition(record.topic, record.partition)
            assert eventually(lambda: (offsets.committed(partition) or 0) > record.offset)
    finally:
        bus.close()
    assert chair_notifications() == before


def test_invalid_kafka_event_goes_to_dlq():
    broker = os.environ["KAFKA_BOOTSTRAP"]
    partition = TopicPartition(MARKET_TOPIC + ".dlq", 0)
    bus = KafkaEventBus({})
    key = str(uuid4())
    with closing(KafkaConsumer(bootstrap_servers=broker, enable_auto_commit=False)) as consumer:
        consumer.assign([partition])
        consumer.seek(partition, consumer.end_offsets([partition])[partition])
        try:
            bus.send(MARKET_TOPIC, key, {"event_version": 999, "event_id": key})

            def search_dlq():
                for messages in consumer.poll(timeout_ms=500).values():
                    for msg in messages:
                        value = json.loads(msg.value)
                        if base64.b64decode(value["key_b64"]).decode() == key:
                            assert base64.b64decode(value["value_b64"]) == serialize(
                                {"event_version": 999, "event_id": key})
                            assert value["group"] == "monitoring-service"
                            return msg

            assert eventually(search_dlq)
        finally:
            bus.close()
