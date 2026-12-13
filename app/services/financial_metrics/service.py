import calendar
import re
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Optional, Sequence

from app.clients.dto import (BankPeriodMetricsDTO, MetricsTrendPointDTO, PortfolioGroupDTO, PortfolioSummaryDTO,
                             ProductFilterDTO, ProductPeriodFactDTO, ReportingPeriodDTO, SortDTO)
from app.clients.events import EventPublisher, publish_on_commit
from app.clients.interfaces import RatePolicyClient
from app.services.financial_metrics.models import BankPeriodMetrics, ProductPeriodFact, ReportingPeriod
from app.services.financial_metrics.repository import FinanceRepository
from app.shared.db import ServiceDatabase
from app.shared.enums import PeriodStatus, ProductKind, SortDirection, UserRole
from app.shared.errors import NotFoundError, PreconditionError, ValidationError
from app.shared.ids import stable_id
from app.shared.security import Actor, require_role

MONEY = Decimal("0.01")
PCT = Decimal("0.0001")
LABEL_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
PRODUCER = "financial-metrics-service"


@dataclass(frozen=True)
class FactInput:
    product_id: uuid.UUID
    avg_balance: Decimal
    interest_amount: Decimal
    avg_rate: Decimal
    new_volume: Decimal


def period_dto(p: ReportingPeriod) -> ReportingPeriodDTO:
    return ReportingPeriodDTO(id=p.id, label=p.label, period_start=p.period_start,
                              period_end=p.period_end, status=PeriodStatus(p.status))


def fact_dto(f: ProductPeriodFact) -> ProductPeriodFactDTO:
    return ProductPeriodFactDTO(id=f.id, period_id=f.period_id, product_id=f.product_id,
                                product_type=ProductKind(f.product_type), avg_balance=f.avg_balance,
                                interest_amount=f.interest_amount, avg_rate=f.avg_rate,
                                new_volume=f.new_volume)


def metrics_dto(m: BankPeriodMetrics) -> BankPeriodMetricsDTO:
    return BankPeriodMetricsDTO(period_id=m.period_id, interest_income=m.interest_income,
                                interest_expense=m.interest_expense,
                                net_interest_income=m.net_interest_income,
                                avg_earning_assets=m.avg_earning_assets,
                                avg_interest_bearing_liabilities=m.avg_interest_bearing_liabilities,
                                nim=m.nim, spread=m.spread, calculated_at=m.calculated_at)


def calculate_metrics(facts: Sequence[ProductPeriodFactDTO]) -> dict:
    loans = [f for f in facts if f.product_type == ProductKind.LOAN]
    deposits = [f for f in facts if f.product_type == ProductKind.DEPOSIT]
    income = sum((f.interest_amount for f in loans), Decimal("0"))
    expense = sum((f.interest_amount for f in deposits), Decimal("0"))
    assets = sum((f.avg_balance for f in loans), Decimal("0"))
    liabilities = sum((f.avg_balance for f in deposits), Decimal("0"))
    if assets == 0 or liabilities == 0:
        raise PreconditionError("Для расчета показателей нужны факты и по кредитам, и по депозитам")
    nii = income - expense
    nim = nii * 12 / assets * 100
    spread = (income / assets - expense / liabilities) * 12 * 100
    return dict(interest_income=income.quantize(MONEY), interest_expense=expense.quantize(MONEY),
                net_interest_income=nii.quantize(MONEY), avg_earning_assets=assets.quantize(MONEY),
                avg_interest_bearing_liabilities=liabilities.quantize(MONEY),
                nim=nim.quantize(PCT), spread=spread.quantize(PCT))


def _change_pct(prev: Decimal, cur: Decimal) -> Optional[Decimal]:
    return ((cur - prev) / prev * 100).quantize(Decimal("0.01")) if prev else None


class FinancialMetricsService:
    def __init__(self, db: ServiceDatabase, rate_policy: RatePolicyClient, events: EventPublisher):
        self.db = db
        self.rate_policy = rate_policy
        self.events = events

    def list_periods(self) -> list[ReportingPeriodDTO]:
        with self.db.session() as s:
            return [period_dto(p) for p in FinanceRepository(s).list_periods()]

    def get_period(self, period_id: uuid.UUID) -> ReportingPeriodDTO:
        with self.db.session() as s:
            return period_dto(self._period(FinanceRepository(s), period_id))

    @staticmethod
    def _period(repo: FinanceRepository, period_id: uuid.UUID, *, for_update: bool = False) -> ReportingPeriod:
        p = repo.get_period(period_id, for_update=for_update)
        if p is None:
            raise NotFoundError("Отчетный период", period_id)
        return p

    def get_latest_closed_period(self) -> Optional[ReportingPeriodDTO]:
        with self.db.session() as s:
            p = FinanceRepository(s).latest_closed()
            return period_dto(p) if p else None

    def get_period_facts(self, period_id: uuid.UUID, product_ids: Optional[Sequence[uuid.UUID]] = None,
                         product_type: Optional[ProductKind] = None,
                         sort: Optional[SortDTO] = None) -> list[ProductPeriodFactDTO]:
        self.get_period(period_id)
        with self.db.session() as s:
            facts = FinanceRepository(s).facts(period_id, product_ids,
                                               product_type.value if product_type else None,
                                               sort.field if sort else None,
                                               not sort or sort.direction == SortDirection.DESC)
            return [fact_dto(f) for f in facts]

    def get_bank_metrics(self, period_id: uuid.UUID) -> Optional[BankPeriodMetricsDTO]:
        self.get_period(period_id)
        with self.db.session() as s:
            m = FinanceRepository(s).metrics(period_id)
            return metrics_dto(m) if m else None

    def portfolio_summary(self, period_id: uuid.UUID) -> PortfolioSummaryDTO:
        with self.db.session() as s:
            repo = FinanceRepository(s)
            self._period(repo, period_id)
            rows = repo.portfolio_groups(period_id)
        if not rows:
            raise PreconditionError("За период не загружены фактические данные")
        total_balance = sum((Decimal(str(r[2])) for r in rows), Decimal("0"))
        groups, income, expense = [], Decimal("0"), Decimal("0")
        for ptype, count, balance, interest, weighted in rows:
            balance, interest, weighted = Decimal(str(balance)), Decimal(str(interest)), Decimal(str(weighted))
            if ptype == ProductKind.LOAN.value:
                income += interest
            else:
                expense += interest
            groups.append(PortfolioGroupDTO(
                product_type=ProductKind(ptype), product_count=int(count), total_balance=balance.quantize(MONEY),
                total_interest=interest.quantize(MONEY),
                weighted_avg_rate=(weighted / balance).quantize(Decimal("0.001")) if balance else Decimal("0"),
                balance_share_pct=(balance / total_balance * 100).quantize(Decimal("0.01"))))
        return PortfolioSummaryDTO(period_id=period_id, groups=groups, total_balance=total_balance.quantize(MONEY),
                                   net_interest_income=(income - expense).quantize(MONEY))

    def metrics_trend(self, date_from: Optional[date] = None,
                      date_to: Optional[date] = None) -> list[MetricsTrendPointDTO]:
        if date_from and date_to and date_from > date_to:
            raise ValidationError("Дата начала интервала позже даты окончания")
        with self.db.session() as s:
            rows = FinanceRepository(s).closed_periods_with_metrics()
            data = [(period_dto(p), metrics_dto(m)) for p, m in rows]
        points, prev = [], None
        for p, m in data:
            point = MetricsTrendPointDTO(
                period_id=p.id, label=p.label, net_interest_income=m.net_interest_income, nim=m.nim,
                spread=m.spread,
                nii_change=(m.net_interest_income - prev.net_interest_income) if prev else None,
                nii_change_pct=_change_pct(prev.net_interest_income, m.net_interest_income) if prev else None,
                nim_change=(m.nim - prev.nim) if prev else None)
            prev = m
            if (date_from and p.period_end < date_from) or (date_to and p.period_start > date_to):
                continue
            points.append(point)
        return points

    def load_period_facts(self, actor: Actor, label: str, period_start: date, period_end: date,
                          facts: Sequence[FactInput]) -> ReportingPeriodDTO:
        require_role(actor, UserRole.ANALYST, action="загрузку фактических данных")
        self._validate_period(label, period_start, period_end)
        if not facts:
            raise ValidationError("Не передано ни одного факта", field="facts")
        ids = [f.product_id for f in facts]
        if len(set(ids)) != len(ids):
            raise ValidationError("Продукт указан в загрузке несколько раз", field="facts")
        for f in facts:
            if f.avg_balance < 0 or f.interest_amount < 0 or f.new_volume < 0:
                raise ValidationError("Остатки, проценты и объемы не могут быть отрицательными", field="facts")
            if not Decimal("0") <= f.avg_rate <= Decimal("100"):
                raise ValidationError("Средняя ставка должна быть в диапазоне от 0 до 100 %", field="avgRate")
        products = {p.id: p for p in self.rate_policy.get_products_by_ids(ids)}
        unknown = [str(i) for i in ids if i not in products]
        if unknown:
            raise ValidationError("Неизвестные продукты: " + ", ".join(unknown), field="productId")
        now = datetime.now(timezone.utc)
        with self.db.session() as s:
            repo = FinanceRepository(s)
            period = repo.get_period_by_label(label, for_update=True)
            if period is None:
                period = ReportingPeriod(id=stable_id(f"period:{label}"), label=label,
                                         period_start=period_start, period_end=period_end, status="OPEN")
                repo.add(period)
                s.flush()
            elif period.status == PeriodStatus.CLOSED.value:
                raise PreconditionError(f"Период {label} закрыт, загрузка фактов невозможна")
            for f in facts:
                row = repo.fact(period.id, f.product_id) or ProductPeriodFact(
                    id=stable_id(f"fact:{label}:{f.product_id}"), period_id=period.id, product_id=f.product_id)
                row.product_type = products[f.product_id].product_type.value
                row.avg_balance, row.interest_amount = f.avg_balance, f.interest_amount
                row.avg_rate, row.new_volume, row.loaded_at = f.avg_rate, f.new_volume, now
                repo.add(row)
            return period_dto(period)

    @staticmethod
    def _validate_period(label: str, start: date, end: date) -> None:
        if not LABEL_RE.match(label or ""):
            raise ValidationError("Обозначение периода должно иметь формат ГГГГ-ММ", field="periodLabel")
        year, month = map(int, label.split("-"))
        last_day = calendar.monthrange(year, month)[1]
        if start != date(year, month, 1) or end != date(year, month, last_day):
            raise ValidationError(f"Период {label} должен начинаться 1-го и заканчиваться {last_day}-го числа",
                                  field="periodStart")
        if end >= date.today():
            raise ValidationError("Фактические данные загружаются только за завершившийся месяц",
                                  field="periodEnd")

    def close_period(self, actor: Actor, period_id: uuid.UUID,
                     closed_at: Optional[datetime] = None) -> ReportingPeriodDTO:
        require_role(actor, UserRole.ANALYST, action="закрытие отчетного периода")
        closed_at = closed_at or datetime.now(timezone.utc)
        with self.db.session() as s:
            repo = FinanceRepository(s)
            period = self._period(repo, period_id, for_update=True)
            if period.status == PeriodStatus.CLOSED.value:
                raise PreconditionError(f"Период {period.label} уже закрыт")
            previous_open = [p for p in repo.list_periods()
                             if p.period_start < period.period_start and p.status == PeriodStatus.OPEN.value]
            if previous_open:
                raise PreconditionError(f"Сначала нужно закрыть предыдущий период {previous_open[-1].label}")
            values = calculate_metrics([fact_dto(f) for f in repo.facts(period_id)])
            m = BankPeriodMetrics(id=stable_id(f"metrics:{period.label}"), period_id=period.id,
                                  calculated_at=closed_at, **values)
            repo.add(m)
            period.status, period.closed_at = PeriodStatus.CLOSED.value, closed_at
            s.flush()
            result = period_dto(period)
            payload = {"period_id": period.id, "label": period.label, **values}
            publish_on_commit(self.events, s, "PeriodMetricsCalculated", period_id, PRODUCER, payload)
        return result
