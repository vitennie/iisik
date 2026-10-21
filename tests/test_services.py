from datetime import date
from decimal import Decimal as D

import pytest

from app.clients.dto import ProposalFilterDTO, RateChangeDTO
from app.services.rate_policy.seed import pid, prop_id
from app.shared.enums import ProposalStatus, ScenarioStatus
from app.shared.errors import NotFoundError, PreconditionError, ServiceUnavailableError, ValidationError
from app.shared.ids import stable_id


def test_current_rate_respects_history(container):
    rp = container.rate_policy_client
    assert rp.get_current_rate(pid("DEP_RET_BYN_3M"), date(2026, 6, 30)).rate == D("10.500")
    assert rp.get_current_rate(pid("DEP_RET_BYN_3M"), date(2026, 7, 1)).rate == D("10.000")


def test_spread_uses_market_stub(container):
    assert container.rate_policy_client.get_spread_to_benchmark(pid("DEP_RET_BYN_3M"), date(2026, 10, 4)) == D("-0.9000")


def test_not_found_passes_through_stub(container):
    with pytest.raises(NotFoundError):
        container.rate_policy_client.get_product(stable_id("nope"))


def test_periods_and_metrics(container):
    periods = container.finance_client.list_periods()
    assert [p.label for p in periods][:2] == ["2026-09", "2026-08"]
    latest = container.finance_client.get_latest_closed_period()
    assert latest.label == "2026-08"
    m = container.finance_client.get_bank_metrics(latest.id)
    assert m.net_interest_income == m.interest_income - m.interest_expense
    assert D("4") < m.nim < D("7")


def test_proposal_has_impact_from_event(container):
    p = container.rate_policy_client.get_proposal(prop_id("P2"))
    assert p.status == ProposalStatus.SUBMITTED
    assert p.impact_scenario_id is not None and p.impact_nii_delta > 0


def test_outdated_scenarios(container):
    s1 = container.analysis_client.get_scenario(stable_id("scenario:S1"))
    s3 = container.analysis_client.get_scenario(stable_id("scenario:S3"))
    assert s1.status == ScenarioStatus.OUTDATED and s3.status == ScenarioStatus.CALCULATED


def test_preview_validation(container):
    a = container.analysis_client
    with pytest.raises(ValidationError):
        a.preview(stable_id("period:2026-08"), 0, [RateChangeDTO(pid("DEP_RET_BYN_12M"), D("11"))])
    with pytest.raises(PreconditionError):
        a.preview(stable_id("period:2026-09"), 12, [RateChangeDTO(pid("DEP_RET_BYN_12M"), D("11"))])
    res = a.preview(stable_id("period:2026-08"), 12, [RateChangeDTO(pid("DEP_RET_BYN_12M"), D("11"))])
    assert res.nii_delta > 0


def test_unavailable_service_degrades(container):
    container.unavailable = {"market_data"}
    try:
        with pytest.raises(ServiceUnavailableError):
            container.market_client.list_indicators()
        overview = container.rate_policy_client.get_rate_overview(date(2026, 10, 4))
        assert overview and all(o.spread is None for o in overview)
    finally:
        container.unavailable = set()


def test_list_proposals_filter(container):
    items = container.rate_policy_client.list_proposals(ProposalFilterDTO(status=ProposalStatus.APPROVED))
    assert len(items) == 2
