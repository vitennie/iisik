from datetime import date, datetime, timezone
from decimal import Decimal

from app.clients.dto import RateChangeDTO, ScenarioDTO
from app.services.impact_analysis.service import ImpactAnalysisService
from app.services.rate_policy.seed import pid, prop_id
from app.shared.ids import user_id as uid
from app.shared.ids import stable_id

D = Decimal


def period(label: str):
    return stable_id(f"period:{label}")


def scenario_id(key: str):
    return stable_id(f"scenario:{key}")


def _ts(d: date, hour=11):
    return datetime(d.year, d.month, d.day, hour, 0, tzinfo=timezone.utc)


def seed(service: ImpactAnalysisService) -> list[ScenarioDTO]:
    if service.list_scenarios():
        return []
    created = []
    created.append(service.save_forecast(
        "S1", "Снижение ставки по депозиту «Гибкий» 3 мес. до 10,0 %", period("2026-05"), 12, uid("rate_manager"),
        [RateChangeDTO(pid("DEP_RET_BYN_3M"), D("10.000"), D("-3"))],
        proposal_id=prop_id("P1"), rates_on=date(2026, 6, 12), created_at=_ts(date(2026, 6, 12))))
    created.append(service.save_forecast(
        "S2", "Снижение ставки по кредиту на недвижимость до 11,5 %", period("2026-06"), 12, uid("rate_manager"),
        [RateChangeDTO(pid("LOAN_RET_BYN_MORT"), D("11.500"), D("6"))],
        proposal_id=prop_id("P3"), rates_on=date(2026, 7, 10), created_at=_ts(date(2026, 7, 10))))
    created.append(service.save_forecast(
        "S3", "Снижение ставки по депозиту «Стабильный» 12 мес. до 11,0 %", period("2026-08"), 12, uid("rate_manager"),
        [RateChangeDTO(pid("DEP_RET_BYN_12M"), D("11.000"), D("-2"))],
        proposal_id=prop_id("P2"), rates_on=date(2026, 9, 24), created_at=_ts(date(2026, 9, 24))))
    created.append(service.save_forecast(
        "S5", "Комплексный сценарий: снижение розничных депозитных ставок в BYN на 0,25 п. п.", period("2026-08"), 6,
        uid("analyst"),
        [RateChangeDTO(pid("DEP_RET_BYN_3M"), D("9.750"), D("-1")),
         RateChangeDTO(pid("DEP_RET_BYN_6M"), D("10.750"), D("-1")),
         RateChangeDTO(pid("DEP_RET_BYN_12M"), D("11.250"), D("-1.5"))],
        rates_on=date(2026, 9, 25), created_at=_ts(date(2026, 9, 25), 14)))
    created.append(service.save_retrospective(
        "S4", "Ретроспективный анализ: кредит на недвижимость, июль → август 2026 г.",
        pid("LOAN_RET_BYN_MORT"), period("2026-07"), period("2026-08"), uid("analyst"),
        created_at=_ts(date(2026, 9, 8))))
    service.handle_product_rate_changed(pid("DEP_RET_BYN_3M"), D("10.000"))
    service.handle_product_rate_changed(pid("LOAN_RET_BYN_MORT"), D("11.500"))
    return created
