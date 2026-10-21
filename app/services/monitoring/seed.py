from datetime import date, datetime, timezone
from decimal import Decimal

from app.clients.interfaces import FinancialMetricsClient, MarketDataClient
from app.services.monitoring.models import Alert, MonitoringRule, Notification
from app.services.monitoring.repository import MonitoringRepository
from app.services.monitoring.service import MonitoringService
from app.services.rate_policy.seed import pid
from app.shared.ids import user_id as uid
from app.shared.ids import stable_id

D = Decimal

RULES = [
    ("R1", "ЧПМ банка не ниже 5,00 %", "MIN_NIM", None, "LESS_THAN", "5.0000", "CRITICAL"),
    ("R2", "Депозит «Гибкий» 3 мес.: отставание от рынка не более 0,75 п. п.", "SPREAD_TO_BENCHMARK",
     "DEP_RET_BYN_3M", "LESS_THAN", "-0.7500", "WARNING"),
    ("R3", "Депозит «Стабильный» 12 мес.: превышение рынка не более 0,50 п. п.", "SPREAD_TO_BENCHMARK",
     "DEP_RET_BYN_12M", "GREATER_THAN", "0.5000", "WARNING"),
    ("R4", "Кредит на оборотные средства: маржа к ставке рефинансирования не менее 3,00 п. п.",
     "SPREAD_TO_BENCHMARK", "LOAN_CORP_BYN_WC", "LESS_THAN", "3.0000", "CRITICAL"),
]


def rule_id(key: str):
    return stable_id(f"rule:{key}")


def _ts(d: date, hour=9):
    return datetime(d.year, d.month, d.day, hour, 0, tzinfo=timezone.utc)


def seed(service: MonitoringService, market: MarketDataClient, finance: FinancialMetricsClient) -> None:
    db = service.db
    with db.session() as s:
        if MonitoringRepository(s).list_rules(active_only=False):
            return
    today = date.today()
    for ind in market.list_indicators():
        v = market.get_latest_value(ind.code, today)
        if v:
            service.handle_indicator_value_recorded(ind.code, v.value_date, v.value)

    with db.session() as s:
        repo = MonitoringRepository(s)
        for key, name, rtype, product, cmp, thr, sev in RULES:
            repo.add(MonitoringRule(id=rule_id(key), name=name, rule_type=rtype,
                                    product_id=pid(product) if product else None, comparison=cmp,
                                    threshold=D(thr), severity=sev, is_active=True,
                                    created_by=uid("risk_manager"), created_at=_ts(date(2026, 5, 4))))
    latest = finance.get_latest_closed_period()
    if latest:
        m = finance.get_bank_metrics(latest.id)
        if m is not None:
            service.record_check(rule_id("R1"), m.nim, m.calculated_at)
    for key in ("R2", "R3", "R4"):
        value = service.current_value(rule_id(key), date(2026, 10, 1))
        if value is not None:
            service.record_check(rule_id(key), value, _ts(date(2026, 10, 1)))

    with db.session() as s:
        repo = MonitoringRepository(s)
        alerts = [
            ("A1", "R2", "DEP_RET_BYN_3M", "-0.9000", "-0.7500", "WARNING",
             "Ставка по депозиту «Гибкий» 3 мес. ниже среднерыночной на 0,90 п. п. – риск оттока средств",
             "OPEN", date(2026, 10, 1), None),
            ("A2", "R3", "DEP_RET_BYN_12M", "0.5500", "0.5000", "WARNING",
             "Ставка по депозиту «Стабильный» 12 мес. выше среднерыночной на 0,55 п. п. – переплата процентов",
             "ACKNOWLEDGED", date(2026, 9, 1), ("risk_manager", date(2026, 9, 2))),
            ("A3", "R4", "LOAN_CORP_BYN_WC", "2.9500", "3.0000", "CRITICAL",
             "Маржа кредита на оборотные средства к ставке рефинансирования ниже 3,00 п. п.",
             "RESOLVED", date(2026, 3, 2), ("risk_manager", date(2026, 3, 2))),
        ]
        for key, rule, product, val, thr, sev, msg, status, detected, ack in alerts:
            repo.add(Alert(id=stable_id(f"alert:{key}"), rule_id=rule_id(rule), product_id=pid(product),
                           detected_value=D(val), threshold=D(thr), severity=sev, message=msg, status=status,
                           detected_at=_ts(detected), acknowledged_by=uid(ack[0]) if ack else None,
                           acknowledged_at=_ts(ack[1], 11) if ack else None))
        s.flush()
        notes = [
            ("N1", "risk_manager", "A1", "AlertRaised", "Нарушено правило мониторинга",
             "Депозит «Гибкий» 3 мес.: спред к рынку −0,90 п. п. (порог −0,75 п. п.)", False, date(2026, 10, 1)),
            ("N2", "rate_manager", "A1", "AlertRaised", "Нарушено правило мониторинга",
             "Депозит «Гибкий» 3 мес.: спред к рынку −0,90 п. п. (порог −0,75 п. п.)", False, date(2026, 10, 1)),
            ("N3", "alco_chair", None, "RateProposalSubmitted", "Предложение направлено на КУАП",
             "Депозит «Стабильный» 12 мес.: 11,500 % → 11,000 % с 15.01.2027", False, date(2026, 9, 29)),
            ("N4", "alco_member", None, "RateProposalSubmitted", "Предложение направлено на КУАП",
             "Депозит «Стабильный» 12 мес.: 11,500 % → 11,000 % с 15.01.2027", True, date(2026, 9, 29)),
            ("N5", "rate_manager", None, "ImpactScenarioCalculated", "Расчет сценария завершен",
             "Сценарий «Снижение ставки по депозиту «Стабильный» 12 мес. до 11,0 %» рассчитан", True, date(2026, 9, 24)),
            ("N6", "rate_manager", None, "RateProposalDecided", "Предложение отклонено КУАП",
             "Депозит «Доходный» 6 мес.: повышение до 12,000 % отклонено", True, date(2026, 8, 20)),
        ]
        for key, who, alert, etype, title, body, read, when in notes:
            repo.add(Notification(id=stable_id(f"notification:{key}"), recipient_id=uid(who),
                                  alert_id=stable_id(f"alert:{alert}") if alert else None, event_type=etype,
                                  title=title, body=body, is_read=read, created_at=_ts(when, 12)))
