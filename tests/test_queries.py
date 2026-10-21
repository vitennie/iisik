from datetime import date
from decimal import Decimal as D

from app.clients.dto import ProductFilterDTO, ProposalFilterDTO, SortDTO
from app.services.rate_policy.seed import prop_id
from app.shared.enums import ProductKind, RateChangeDirection, SortDirection
from app.shared.ids import stable_id
from tests.conftest import gql


def test_proposal_filters_and_sort(container):
    rp = container.rate_policy_client
    dec = rp.list_proposals(ProposalFilterDTO(direction=RateChangeDirection.DECREASE))
    assert {p.id for p in dec} == {prop_id("P1"), prop_id("P2"), prop_id("P3")}
    loans = rp.list_proposals(ProposalFilterDTO(product_type=ProductKind.LOAN))
    assert {p.id for p in loans} == {prop_id("P3"), prop_id("P4")}
    by_nii = rp.list_proposals(sort=SortDTO("NII_DELTA", SortDirection.DESC))
    values = [p.impact_nii_delta for p in by_nii if p.impact_nii_delta is not None]
    assert values == sorted(values, reverse=True) and by_nii[-1].impact_nii_delta is None
    by_change = rp.list_proposals(sort=SortDTO("RATE_CHANGE", SortDirection.ASC))
    assert by_change[0].rate_change <= by_change[-1].rate_change


def test_proposal_statistics(container):
    st = container.rate_policy_client.proposal_statistics()
    counts = {c.status: c.count for c in st.by_status}
    assert st.total == 5 and counts["APPROVED"] == 2 and counts["REJECTED"] == 1
    assert st.approval_rate == D("66.7")


def test_products_sorted_by_spread(container):
    items = container.rate_policy_client.list_products(ProductFilterDTO(), SortDTO("SPREAD", SortDirection.DESC),
                                                       date(2026, 10, 4))
    assert items[0].code == "LOAN_RET_BYN_CONS"


def test_portfolio_and_trend(container):
    s = container.finance_client.portfolio_summary(stable_id("period:2026-08"))
    groups = {g.product_type: g for g in s.groups}
    assert groups[ProductKind.LOAN].product_count == 3 and groups[ProductKind.DEPOSIT].product_count == 5
    assert sum(g.balance_share_pct for g in s.groups) == D("100.00")
    trend = container.finance_client.metrics_trend()
    assert [p.label for p in trend] == ["2026-05", "2026-06", "2026-07", "2026-08"]
    assert trend[0].nii_change is None and trend[1].nii_change is not None


def test_indicator_statistics(container):
    st = container.market_client.get_statistics("REFINANCING_RATE", date(2026, 1, 1), date(2026, 12, 31))
    assert st.count == 3 and st.min_value == D("9.0000") and st.change == D("-0.5000")


def test_graphql_sort_and_aggregates(client):
    data = gql(client, """{
      rateProposals(filter: {direction: DECREASE}, sort: {field: NII_DELTA, direction: DESC}) { status }
      proposalStatistics { total approvalRate byStatus { status count } }
      alertStatistics { total openCritical }
      metricsTrend { label niiChange }
      marketIndicator(code: "REFINANCING_RATE") { statistics(from: "2026-01-01", to: "2026-12-31") { count change } }
    }""", user="rate_manager")
    assert "errors" not in data, data
    assert data["data"]["proposalStatistics"]["total"] == 5
    assert data["data"]["marketIndicator"]["statistics"]["count"] == 3


def test_graphql_mutation_requires_user(fresh_client):
    m = """mutation($id: ID!) { submitRateProposal(proposalId: $id) { status } }"""
    data = gql(fresh_client, m, {"id": str(prop_id("P4"))})
    assert data["errors"][0]["extensions"]["code"] == "UNAUTHENTICATED"
    data = gql(fresh_client, m, {"id": str(prop_id("P4"))}, user="analyst")
    assert data["errors"][0]["extensions"]["code"] == "FORBIDDEN"
    data = gql(fresh_client, m, {"id": str(prop_id("P4"))}, user="rate_manager")
    assert data["errors"][0]["extensions"]["code"] == "FAILED_PRECONDITION"


def test_graphql_create_proposal(fresh_client):
    m = """mutation($input: CreateRateProposalInput!) {
      createRateProposal(input: $input) { status currentRate proposedRate rateChange author { fullName } } }"""
    later = date.fromordinal(date.today().toordinal() + 40).isoformat()
    data = gql(fresh_client, m, {"input": {"productId": str(stable_id("product:DEP_RET_BYN_6M")),
                                           "proposedRate": "10.75", "effectiveFrom": later,
                                           "justification": "Выравнивание ставки со средним уровнем рынка"}},
               user="rate_manager")
    assert "errors" not in data, data
    p = data["data"]["createRateProposal"]
    assert p["status"] == "DRAFT" and p["rateChange"] == "-0.250"
