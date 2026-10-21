from pathlib import Path

from graphql import build_schema, is_object_type

from app.services.rate_policy.seed import pid, prop_id
from tests.conftest import gql


def test_products_with_related_data(client):
    data = gql(client, """{ products(filter: {productType: DEPOSIT}) {
        code currentRate { rate } benchmark { code latestValue { value } } } }""", user="analyst")
    assert "errors" not in data
    codes = [p["code"] for p in data["data"]["products"]]
    assert "DEP_RET_BYN_12M" in codes and all(c.startswith("DEP") for c in codes)


def test_proposal_card_aggregates_services(client):
    data = gql(client, """query($id: ID!) { rateProposal(id: $id) {
        status rateChange author { fullName } product { name }
        impactScenario { status results { metric delta } } decisions { decision } } }""",
               {"id": str(prop_id("P2"))}, user="analyst")
    p = data["data"]["rateProposal"]
    assert p["status"] == "SUBMITTED" and p["rateChange"] == "-0.500"
    assert p["author"]["fullName"].startswith("Мельник")
    assert any(r["metric"] == "NII" for r in p["impactScenario"]["results"])


def test_not_found_error_code(client):
    data = gql(client, '{ product(id: "00000000-0000-0000-0000-000000000000") { name } }', user="analyst")
    assert data["data"]["product"] is None
    assert data["errors"][0]["extensions"]["code"] == "NOT_FOUND"


def test_invalid_id_error_code(client):
    data = gql(client, '{ product(id: "abc") { name } }', user="analyst")
    assert data["errors"][0]["extensions"]["code"] == "BAD_USER_INPUT"


def test_dashboard(client):
    data = gql(client, """{ ratePolicyDashboard(onDate: "2026-10-04") {
        products { product { code } currentRate benchmarkValue spread }
        latestPeriod { label bankMetrics { nim } } pendingProposals { status } openAlerts { severity } } }""",
               user="analyst")
    d = data["data"]["ratePolicyDashboard"]
    assert d["latestPeriod"]["label"] == "2026-08"
    assert {p["status"] for p in d["pendingProposals"]} == {"SUBMITTED"}
    assert len(d["openAlerts"]) == 1


def test_rule_status(client):
    data = gql(client, "{ monitoringRules { name ruleType currentValue isViolated } }", user="risk_manager")
    rules = data["data"]["monitoringRules"]
    assert any(r["isViolated"] for r in rules)


def test_implemented_schema_matches_contract():
    from app.gateway.schema import schema
    root = Path(__file__).resolve().parents[1]
    contract = build_schema((root / "contracts/graphql/schema.graphql").read_text(encoding="utf-8"))
    impl = schema._schema
    problems = []
    for name, t in impl.type_map.items():
        if name.startswith("__") or not is_object_type(t):
            continue
        ct = contract.type_map.get(name)
        if ct is None:
            problems.append(f"тип {name} отсутствует в контракте")
            continue
        for fname, f in t.fields.items():
            cf = ct.fields.get(fname)
            if cf is None:
                problems.append(f"{name}.{fname} отсутствует в контракте")
            elif str(cf.type) != str(f.type):
                problems.append(f"{name}.{fname}: {f.type} != {cf.type}")
            else:
                for aname, a in f.args.items():
                    ca = cf.args.get(aname)
                    if ca is None or str(ca.type) != str(a.type):
                        problems.append(f"{name}.{fname}({aname}) не совпадает с контрактом")
    assert not problems, "\n".join(problems)
