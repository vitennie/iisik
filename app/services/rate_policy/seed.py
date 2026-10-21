from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from app.clients.interfaces import MarketDataClient
from app.services.rate_policy.models import Product, ProposalDecision, RateChangeProposal, RateVersion
from app.services.rate_policy.repository import RatePolicyRepository
from app.shared.db import ServiceDatabase
from app.shared.ids import stable_id

D = Decimal

PRODUCTS = [
    ("DEP_RET_BYN_3M", "Депозит «Гибкий» 3 мес., BYN", "DEPOSIT", "RETAIL", "BYN", 3, "DEPOSIT_MARKET_BYN"),
    ("DEP_RET_BYN_6M", "Депозит «Доходный» 6 мес., BYN", "DEPOSIT", "RETAIL", "BYN", 6, "DEPOSIT_MARKET_BYN"),
    ("DEP_RET_BYN_12M", "Депозит «Стабильный» 12 мес., BYN", "DEPOSIT", "RETAIL", "BYN", 12, "DEPOSIT_MARKET_BYN"),
    ("DEP_RET_USD_12M", "Депозит «Валютный» 12 мес., USD", "DEPOSIT", "RETAIL", "USD", 12, "DEPOSIT_MARKET_USD"),
    ("DEP_CORP_BYN_1M", "Срочный депозит для юридических лиц 1 мес., BYN", "DEPOSIT", "CORPORATE", "BYN", 1, "INTERBANK_ON_BYN"),
    ("LOAN_RET_BYN_CONS", "Потребительский кредит, BYN", "LOAN", "RETAIL", "BYN", 36, "REFINANCING_RATE"),
    ("LOAN_RET_BYN_MORT", "Кредит на недвижимость, BYN", "LOAN", "RETAIL", "BYN", 240, "REFINANCING_RATE"),
    ("LOAN_CORP_BYN_WC", "Кредит на пополнение оборотных средств, BYN", "LOAN", "CORPORATE", "BYN", 12, "REFINANCING_RATE"),
]

PROPOSALS = [
    ("P1", "DEP_RET_BYN_3M", "10.500", "10.000", date(2026, 7, 1), "APPROVED",
     date(2026, 6, 10), date(2026, 6, 15), ("alco_chair", "APPROVE", "Утвердить с 01.07.2026", date(2026, 6, 25)),
     "Снижение стоимости краткосрочного фондирования вслед за снижением ставки рефинансирования."),
    ("P3", "LOAN_RET_BYN_MORT", "12.000", "11.500", date(2026, 8, 1), "APPROVED",
     date(2026, 7, 8), date(2026, 7, 14), ("alco_chair", "APPROVE", "Утвердить; контролировать рост портфеля", date(2026, 7, 23)),
     "Снижение ставки рефинансирования до 9,25 %; ожидается рост выдач на 5–7 % в месяц."),
    ("P5", "DEP_RET_BYN_6M", "11.000", "12.000", date(2026, 9, 1), "REJECTED",
     date(2026, 8, 5), date(2026, 8, 11), ("alco_member", "REJECT", "Ставка уже выше средней по рынку, рост расходов не компенсируется притоком средств", date(2026, 8, 20)),
     "Повышение ставки для привлечения средств физических лиц на полугодовой срок."),
    ("P2", "DEP_RET_BYN_12M", "11.500", "11.000", date(2027, 1, 15), "SUBMITTED",
     date(2026, 9, 22), date(2026, 9, 29), None,
     "Ставка превышает среднерыночную более чем на 0,5 п. п. (сигнал мониторинга); снижение уменьшит процентные расходы."),
    ("P4", "LOAN_RET_BYN_CONS", "15.500", "16.000", date(2027, 2, 1), "DRAFT",
     date(2026, 10, 1), None, None,
     "Рост кредитного риска в сегменте потребительского кредитования; выравнивание с рынком."),
]

RATES = [
    ("DEP_RET_BYN_3M", "10.500", date(2026, 1, 1), date(2026, 6, 30), None),
    ("DEP_RET_BYN_3M", "10.000", date(2026, 7, 1), None, "P1"),
    ("DEP_RET_BYN_6M", "11.000", date(2026, 1, 1), None, None),
    ("DEP_RET_BYN_12M", "11.500", date(2026, 1, 1), None, None),
    ("DEP_RET_USD_12M", "1.800", date(2026, 1, 1), None, None),
    ("DEP_CORP_BYN_1M", "9.000", date(2026, 1, 1), None, None),
    ("LOAN_RET_BYN_CONS", "15.500", date(2026, 1, 1), None, None),
    ("LOAN_RET_BYN_MORT", "12.000", date(2026, 1, 1), date(2026, 7, 31), None),
    ("LOAN_RET_BYN_MORT", "11.500", date(2026, 8, 1), None, "P3"),
    ("LOAN_CORP_BYN_WC", "13.500", date(2026, 1, 1), None, None),
]


def pid(code: str):
    return stable_id(f"product:{code}")


def prop_id(key: str):
    return stable_id(f"proposal:{key}")


def _ts(d: date, hour: int = 10):
    return datetime(d.year, d.month, d.day, hour, 0, tzinfo=timezone.utc)


def seed(db: ServiceDatabase, market: MarketDataClient) -> None:
    from app.shared.ids import user_id as uid
    with db.session() as s:
        repo = RatePolicyRepository(s)
        if repo.list_products(active_only=False):
            return
        bench_of = {}
        for code, name, ptype, seg, cur, term, bench in PRODUCTS:
            repo.add(Product(id=pid(code), code=code, name=name, product_type=ptype, client_segment=seg,
                             currency=cur, term_months=term, benchmark_code=bench, is_active=True))
            bench_of[code] = bench
        s.flush()
        for key, code, cur, new, eff, status, created, submitted, decision, why in PROPOSALS:
            bv = market.get_latest_value(bench_of[code], created)
            repo.add(RateChangeProposal(
                id=prop_id(key), product_id=pid(code), author_id=uid("rate_manager"),
                current_rate=D(cur), proposed_rate=D(new), effective_from=eff, justification=why,
                status=status, benchmark_value=bv.value if bv else None,
                created_at=_ts(created), submitted_at=_ts(submitted) if submitted else None,
                decided_at=_ts(decision[3], 16) if decision else None))
            if decision:
                reviewer, dec, comment, when = decision
                repo.add(ProposalDecision(id=stable_id(f"decision:{key}"), proposal_id=prop_id(key),
                                          reviewer_id=uid(reviewer), decision=dec, comment=comment,
                                          decided_at=_ts(when, 16)))
        s.flush()
        for i, (code, rate, start, end, proposal) in enumerate(RATES):
            created = _ts(start - timedelta(days=5))
            repo.add(RateVersion(id=stable_id(f"rate:{code}:{start}"), product_id=pid(code), rate=D(rate),
                                 effective_from=start, effective_to=end,
                                 proposal_id=prop_id(proposal) if proposal else None, created_at=created))
