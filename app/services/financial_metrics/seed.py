from datetime import date, datetime, timezone
from decimal import Decimal

from app.clients.interfaces import RatePolicyClient
from app.services.financial_metrics.service import FactInput, FinancialMetricsService
from app.services.rate_policy.seed import pid
from app.shared.security import SYSTEM_ACTOR

PERIODS = [("2026-05", date(2026, 5, 1), date(2026, 5, 31)),
           ("2026-06", date(2026, 6, 1), date(2026, 6, 30)),
           ("2026-07", date(2026, 7, 1), date(2026, 7, 31)),
           ("2026-08", date(2026, 8, 1), date(2026, 8, 31)),
           ("2026-09", date(2026, 9, 1), date(2026, 9, 30))]
CLOSED = {"2026-05", "2026-06", "2026-07", "2026-08"}

BALANCES_MLN = {
    "DEP_RET_BYN_3M": [152, 150, 147, 145, 144],
    "DEP_RET_BYN_6M": [238, 240, 243, 246, 248],
    "DEP_RET_BYN_12M": [640, 648, 655, 661, 668],
    "DEP_RET_USD_12M": [305, 307, 306, 308, 309],
    "DEP_CORP_BYN_1M": [515, 522, 518, 525, 530],
    "LOAN_RET_BYN_CONS": [410, 416, 421, 427, 433],
    "LOAN_RET_BYN_MORT": [372, 375, 378, 391, 402],
    "LOAN_CORP_BYN_WC": [1180, 1192, 1205, 1210, 1224],
}
MLN = Decimal("1000000")
CENT = Decimal("0.01")


def seed(service: FinancialMetricsService, rate_policy: RatePolicyClient) -> None:
    if service.list_periods():
        return
    ids = [pid(code) for code in BALANCES_MLN]
    for i, (label, start, end) in enumerate(PERIODS):
        rates = {r.product_id: r.rate for r in rate_policy.get_current_rates(ids, start)}
        facts = []
        for code, series in BALANCES_MLN.items():
            balance = Decimal(series[i]) * MLN
            rate = rates[pid(code)]
            facts.append(FactInput(product_id=pid(code), avg_balance=balance,
                                   interest_amount=(balance * rate / 1200).quantize(CENT),
                                   avg_rate=rate, new_volume=(balance * Decimal("0.08")).quantize(CENT)))
        period = service.load_period_facts(SYSTEM_ACTOR, label, start, end, facts)
        if label in CLOSED:
            closed_at = datetime(end.year, end.month + 1 if end.month < 12 else 1, 5, 12, 0, tzinfo=timezone.utc)
            service.close_period(SYSTEM_ACTOR, period.id, closed_at)
