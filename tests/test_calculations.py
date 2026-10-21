import uuid
from datetime import datetime, timezone
from decimal import Decimal as D

from app.clients.dto import BankPeriodMetricsDTO, ProductPeriodFactDTO, ScenarioRateChangeDTO
from app.services.financial_metrics.service import calculate_metrics
from app.services.impact_analysis.service import calculate_forecast, calculate_retrospective
from app.services.monitoring.service import is_violated
from app.services.rate_policy.service import calc_spread
from app.shared.enums import Comparison, ImpactMetric, ProductKind

PID = uuid.uuid4()


def fact(ptype, balance, interest):
    return ProductPeriodFactDTO(id=uuid.uuid4(), period_id=PID, product_id=uuid.uuid4(), product_type=ptype,
                                avg_balance=D(balance), interest_amount=D(interest), avg_rate=D("0"),
                                new_volume=D("0"))


def test_calculate_metrics():
    m = calculate_metrics([fact(ProductKind.LOAN, "1200", "12"), fact(ProductKind.DEPOSIT, "1000", "5")])
    assert m["net_interest_income"] == D("7.00")
    assert m["nim"] == D("7.0000")
    assert m["spread"] == D("6.0000")


def test_forecast_deposit_rate_cut_increases_nii():
    metrics = BankPeriodMetricsDTO(period_id=PID, interest_income=D("100"), interest_expense=D("60"),
                                   net_interest_income=D("40"), avg_earning_assets=D("10000"),
                                   avg_interest_bearing_liabilities=D("8000"), nim=D("4.8"), spread=D("1"),
                                   calculated_at=datetime.now(timezone.utc))
    change = ScenarioRateChangeDTO(product_id=PID, product_type=ProductKind.DEPOSIT, base_balance=D("1200"),
                                   current_rate=D("10"), new_rate=D("9"), volume_change_pct=D("0"))
    res = calculate_forecast([change], metrics, 12)
    nii = next(r for r in res if r.product_id is None and r.metric == ImpactMetric.NII)
    assert nii.base_value == D("480.00")
    assert nii.delta == D("12.00")


def test_retrospective_effects():
    res = calculate_retrospective(PID, ProductKind.LOAN, D("1200"), D("12"), D("12"), D("1320"), D("11"), D("12.1"))
    by = {r.metric: r for r in res if r.product_id is not None}
    assert by[ImpactMetric.RATE_EFFECT].projected_value == D("-1.10")
    assert by[ImpactMetric.VOLUME_EFFECT].projected_value == D("1.20")


def test_spread_and_rule_check():
    assert calc_spread(D("10.0"), D("10.9")) == D("-0.9000")
    assert calc_spread(None, D("1")) is None
    assert is_violated(D("-0.9"), Comparison.LESS_THAN, D("-0.75"))
    assert not is_violated(D("4.5"), Comparison.LESS_THAN, D("3"))
    assert is_violated(D("0.6"), Comparison.GREATER_THAN, D("0.5"))
    assert not is_violated(None, Comparison.GREATER_THAN, D("0.5"))
