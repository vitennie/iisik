"""Run the selected fault-injection phase against Compose."""

import os
from decimal import Decimal

import pytest

from tests.conftest import code, gql, login
from tests.test_compose import AUGUST, call, event_for, eventually, gateway


PHASE = os.getenv("RATEMON_OUTAGE_PHASE")


def phase(name):
    return pytest.mark.skipif(PHASE != name, reason=f"requires outage phase {name}")


@phase("market-off")
def test_market_down(gateway):
    token = login(gateway, "analyst")
    body = gql(gateway, "{ marketIndicator(code:\"REFINANCING_RATE\"){ code } reportingPeriods{ id } }", token=token)
    assert code(body) == "SERVICE_UNAVAILABLE"
    assert body["data"]["marketIndicator"] is None
    assert body["data"]["reportingPeriods"]
    state = call(gateway, "{ ratePolicyDashboard { products { currentRate spread } } }", token)
    products = state["ratePolicyDashboard"]["products"]
    assert products and any(p["currentRate"] for p in products)
    assert all(p["spread"] is None for p in products)


@phase("market-on")
def test_market_recovered(gateway):
    token = login(gateway, "analyst")
    assert eventually(lambda: gql(gateway, "{ marketIndicators { code } }", token=token).get("data"))


def scenario_name():
    return "Kafka recovery " + os.environ["RATEMON_OUTAGE_MARKER"]


@phase("kafka-off")
def test_mutation_commits_during_kafka_outage(gateway):
    token = login(gateway, "analyst")
    data = call(gateway, """{
      products(filter:{search:"DEP_RET_BYN_6M"}){ id currentRate{ rate } }
      reportingPeriods{ id label }
    }""", token)
    product = data["products"][0]
    period_id = next(p["id"] for p in data["reportingPeriods"] if p["label"] == AUGUST)
    scenario = call(gateway, """mutation($i:RunForecastInput!){
      runForecastAnalysis(input:$i){ id status }
    }""", token, i={
        "name": scenario_name(), "basePeriodId": period_id, "horizonMonths": 3,
        "changes": [{"productId": product["id"],
                     "newRate": str(Decimal(product["currentRate"]["rate"]) - Decimal("0.125"))}],
    })["runForecastAnalysis"]
    assert scenario["status"] == "CALCULATED"
    assert event_for(gateway, "ImpactScenarioCalculated", scenario["id"]) is None


@phase("kafka-on")
def test_kafka_recovery_delivers_pending_event(gateway):
    token = login(gateway, "analyst")
    data = call(gateway, "{ impactScenarios { id name } }", token)
    scenario_id = next(s["id"] for s in data["impactScenarios"] if s["name"] == scenario_name())
    assert eventually(lambda: event_for(gateway, "ImpactScenarioCalculated", scenario_id), timeout=45)
    assert eventually(lambda: any(n["eventType"] == "ImpactScenarioCalculated" and scenario_name() in n["body"]
                                  for n in call(gateway, "{ notifications { eventType body } }", token)["notifications"]))
