from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Optional

import strawberry
from strawberry.types import Info

from app.clients import dto
from app.clients.dto import ProposalFilterDTO, SortDTO
from app.gateway.context import actor, clients
from app.gateway.enums import (AlertStatus, ClientSegment, Comparison, DecisionType, ImpactMetric, PeriodStatus,
                               ProductType, ProposalStatus, RuleType, ScenarioStatus, ScenarioType, Severity,
                               UserRole)
from app.gateway.inputs import FactSortInput
from app.shared.errors import NotFoundError
from app.shared.ids import parse_id, parse_optional_id


def _today(on_date: Optional[date]) -> date:
    return on_date or date.today()


@strawberry.type(name="User")
class UserGql:
    id: strawberry.ID
    login: Optional[str]
    full_name: str
    email: str
    role: UserRole
    department: Optional[str]
    is_active: bool

    @classmethod
    def from_dto(cls, d: dto.UserDTO) -> "UserGql":
        return cls(id=strawberry.ID(str(d.id)), login=d.login, full_name=d.full_name, email=d.email, role=d.role,
                   department=d.department, is_active=d.is_active)


@strawberry.type(name="Session", description="Активная сессия пользователя (хранится в Redis)")
class SessionGql:
    session_id: strawberry.ID
    created_at: datetime
    last_seen_at: datetime
    expires_in: int = strawberry.field(description="Оставшееся время жизни сессии без активности, с")
    ip: str
    user_agent: str
    current: bool = strawberry.field(description="Сессия текущего запроса")
    user_id: strawberry.Private[uuid.UUID]

    @classmethod
    def from_dto(cls, d: dto.SessionDTO) -> "SessionGql":
        return cls(session_id=strawberry.ID(d.session_id), created_at=d.created_at, last_seen_at=d.last_seen_at,
                   expires_in=d.expires_in, ip=d.ip, user_agent=d.user_agent, current=d.current, user_id=d.user_id)

    @strawberry.field
    def user(self, info: Info) -> UserGql:
        return _user(info, self.user_id)


@strawberry.type(name="AuthPayload", description="Результат входа: JWT и сведения о сессии")
class AuthPayloadGql:
    access_token: str
    token_type: str
    expires_at: datetime = strawberry.field(description="Окончание срока действия JWT")
    session_id: strawberry.ID
    session_ttl: int = strawberry.field(description="Время жизни сессии без активности, с")
    user: UserGql

    @classmethod
    def from_dto(cls, d: dto.AuthResultDTO) -> "AuthPayloadGql":
        return cls(access_token=d.access_token, token_type=d.token_type, expires_at=d.expires_at,
                   session_id=strawberry.ID(d.session_id), session_ttl=d.session_ttl, user=UserGql.from_dto(d.user))


def _user(info: Info, user_id: uuid.UUID) -> UserGql:
    return UserGql.from_dto(clients(info).users.get_user(user_id))


def _optional_user(info: Info, user_id: Optional[uuid.UUID]) -> Optional[UserGql]:
    return _user(info, user_id) if user_id else None


def _visible_proposal(info: Info, proposal_id: Optional[uuid.UUID]) -> Optional["RateChangeProposalGql"]:
    if proposal_id is None:
        return None
    try:
        return RateChangeProposalGql.from_dto(clients(info).rate_policy.get_proposal(proposal_id, actor(info)))
    except NotFoundError:
        return None


@strawberry.type(name="IndicatorValue")
class IndicatorValueGql:
    date: date
    value: Decimal

    @classmethod
    def from_dto(cls, d: dto.IndicatorValueDTO) -> "IndicatorValueGql":
        return cls(date=d.value_date, value=d.value)


@strawberry.type(name="MarketIndicator")
class MarketIndicatorGql:
    id: strawberry.ID
    code: str
    name: str
    currency: str
    unit: str
    source: str

    @classmethod
    def from_dto(cls, d: dto.MarketIndicatorDTO) -> "MarketIndicatorGql":
        return cls(id=strawberry.ID(str(d.id)), code=d.code, name=d.name, currency=d.currency,
                   unit=d.unit, source=d.source)

    @strawberry.field(description="Актуальное значение на дату (по умолчанию – сегодня)")
    def latest_value(self, info: Info, on_date: Optional[date] = None) -> Optional[IndicatorValueGql]:
        v = clients(info).market.get_latest_value(self.code, _today(on_date))
        return IndicatorValueGql.from_dto(v) if v else None

    @strawberry.field(description="История значений за интервал")
    def values(self, info: Info,
               date_from: Annotated[date, strawberry.argument(name="from")],
               date_to: Annotated[date, strawberry.argument(name="to")]) -> list[IndicatorValueGql]:
        return [IndicatorValueGql.from_dto(v) for v in clients(info).market.list_values(self.code, date_from, date_to)]

    @strawberry.field(description="Статистика значений за интервал (агрегация)")
    def statistics(self, info: Info,
                   date_from: Annotated[date, strawberry.argument(name="from")],
                   date_to: Annotated[date, strawberry.argument(name="to")]) -> IndicatorStatisticsGql:
        st = clients(info).market.get_statistics(self.code, date_from, date_to)
        return IndicatorStatisticsGql(count=st.count, min_value=st.min_value, max_value=st.max_value,
                                      avg_value=st.avg_value, first_value=st.first_value,
                                      last_value=st.last_value, change=st.change)


@strawberry.type(name="Product")
class ProductGql:
    id: strawberry.ID
    code: str
    name: str
    product_type: ProductType
    client_segment: ClientSegment
    currency: str
    term_months: int
    is_active: bool
    benchmark_code: strawberry.Private[str]

    @classmethod
    def from_dto(cls, d: dto.ProductDTO) -> "ProductGql":
        return cls(id=strawberry.ID(str(d.id)), code=d.code, name=d.name, product_type=d.product_type,
                   client_segment=d.client_segment, currency=d.currency, term_months=d.term_months,
                   is_active=d.is_active, benchmark_code=d.benchmark_code)

    @property
    def uid(self) -> uuid.UUID:
        return uuid.UUID(str(self.id))

    @strawberry.field
    def benchmark(self, info: Info) -> MarketIndicatorGql:
        return MarketIndicatorGql.from_dto(clients(info).market.get_indicator(self.benchmark_code))

    @strawberry.field(description="Ставка, действующая на дату")
    def current_rate(self, info: Info, on_date: Optional[date] = None) -> Optional[RateVersionGql]:
        v = clients(info).rate_policy.get_current_rate(self.uid, _today(on_date))
        return RateVersionGql.from_dto(v) if v else None

    @strawberry.field
    def rate_history(self, info: Info,
                     date_from: Annotated[Optional[date], strawberry.argument(name="from")] = None,
                     date_to: Annotated[Optional[date], strawberry.argument(name="to")] = None,
                     ) -> list[RateVersionGql]:
        return [RateVersionGql.from_dto(v)
                for v in clients(info).rate_policy.get_rate_history(self.uid, date_from, date_to)]

    @strawberry.field(description="Спред ставки продукта к ориентиру, п. п.")
    def spread_to_benchmark(self, info: Info, on_date: Optional[date] = None) -> Optional[Decimal]:
        return clients(info).rate_policy.get_spread_to_benchmark(self.uid, _today(on_date))

    @strawberry.field
    def proposals(self, info: Info, status: Optional[ProposalStatus] = None) -> list[RateChangeProposalGql]:
        items = clients(info).rate_policy.list_proposals(ProposalFilterDTO(status=status, product_id=self.uid),
                                                         viewer=actor(info))
        return [RateChangeProposalGql.from_dto(p) for p in items]

    @strawberry.field
    def period_fact(self, info: Info, period_id: strawberry.ID) -> Optional[ProductPeriodFactGql]:
        facts = clients(info).finance.get_period_facts(parse_id(period_id, "periodId"), [self.uid])
        return ProductPeriodFactGql.from_dto(facts[0]) if facts else None


@strawberry.type(name="RateVersion")
class RateVersionGql:
    id: strawberry.ID
    rate: Decimal
    effective_from: date
    effective_to: Optional[date]
    proposal_id: strawberry.Private[Optional[uuid.UUID]]

    @classmethod
    def from_dto(cls, d: dto.RateVersionDTO) -> "RateVersionGql":
        return cls(id=strawberry.ID(str(d.id)), rate=d.rate, effective_from=d.effective_from,
                   effective_to=d.effective_to, proposal_id=d.proposal_id)

    @strawberry.field
    def proposal(self, info: Info) -> Optional[RateChangeProposalGql]:
        return _visible_proposal(info, self.proposal_id)


@strawberry.type(name="ImpactSummary")
class ImpactSummaryGql:
    scenario_id: strawberry.ID
    nii_delta: Decimal
    nim_delta: Decimal


@strawberry.type(name="ProposalDecision")
class ProposalDecisionGql:
    id: strawberry.ID
    decision: DecisionType
    comment: Optional[str]
    decided_at: datetime
    reviewer_id: strawberry.Private[uuid.UUID]

    @strawberry.field
    def reviewer(self, info: Info) -> UserGql:
        return _user(info, self.reviewer_id)


@strawberry.type(name="RateChangeProposal")
class RateChangeProposalGql:
    id: strawberry.ID
    current_rate: Decimal
    proposed_rate: Decimal
    rate_change: Decimal = strawberry.field(description="proposedRate - currentRate, п. п.")
    effective_from: date
    justification: str
    status: ProposalStatus
    benchmark_value: Optional[Decimal] = strawberry.field(description="Значение ориентира на момент подготовки")
    created_at: datetime
    submitted_at: Optional[datetime]
    decided_at: Optional[datetime]
    product_id: strawberry.Private[uuid.UUID]
    author_id: strawberry.Private[uuid.UUID]
    scenario_id: strawberry.Private[Optional[uuid.UUID]]
    nii_delta: strawberry.Private[Optional[Decimal]]
    nim_delta: strawberry.Private[Optional[Decimal]]

    @classmethod
    def from_dto(cls, d: dto.ProposalDTO) -> "RateChangeProposalGql":
        return cls(id=strawberry.ID(str(d.id)), current_rate=d.current_rate, proposed_rate=d.proposed_rate,
                   rate_change=d.rate_change, effective_from=d.effective_from, justification=d.justification,
                   status=d.status, benchmark_value=d.benchmark_value, created_at=d.created_at,
                   submitted_at=d.submitted_at, decided_at=d.decided_at, product_id=d.product_id,
                   author_id=d.author_id, scenario_id=d.impact_scenario_id, nii_delta=d.impact_nii_delta,
                   nim_delta=d.impact_nim_delta)

    @strawberry.field
    def product(self, info: Info) -> ProductGql:
        return ProductGql.from_dto(clients(info).rate_policy.get_product(self.product_id))

    @strawberry.field
    def author(self, info: Info) -> UserGql:
        return _user(info, self.author_id)

    @strawberry.field(description="Итоги анализа влияния (копия из сервиса анализа)")
    def impact_summary(self) -> Optional[ImpactSummaryGql]:
        if self.scenario_id is None or self.nii_delta is None:
            return None
        return ImpactSummaryGql(scenario_id=strawberry.ID(str(self.scenario_id)), nii_delta=self.nii_delta,
                                nim_delta=self.nim_delta if self.nim_delta is not None else Decimal("0"))

    @strawberry.field
    def impact_scenario(self, info: Info) -> Optional[ImpactScenarioGql]:
        if self.scenario_id is None:
            return None
        return ImpactScenarioGql.from_dto(clients(info).analysis.get_scenario(self.scenario_id))

    @strawberry.field
    def decisions(self, info: Info) -> list[ProposalDecisionGql]:
        return [ProposalDecisionGql(id=strawberry.ID(str(d.id)), decision=d.decision, comment=d.comment,
                                    decided_at=d.decided_at, reviewer_id=d.reviewer_id)
                for d in clients(info).rate_policy.list_decisions(uuid.UUID(str(self.id)))]


@strawberry.type(name="BankPeriodMetrics")
class BankPeriodMetricsGql:
    interest_income: Decimal
    interest_expense: Decimal
    net_interest_income: Decimal
    avg_earning_assets: Decimal
    avg_interest_bearing_liabilities: Decimal
    nim: Decimal = strawberry.field(description="Чистая процентная маржа, % годовых")
    spread: Decimal = strawberry.field(description="Процентный спред, п. п.")
    calculated_at: datetime

    @classmethod
    def from_dto(cls, d: dto.BankPeriodMetricsDTO) -> "BankPeriodMetricsGql":
        return cls(interest_income=d.interest_income, interest_expense=d.interest_expense,
                   net_interest_income=d.net_interest_income, avg_earning_assets=d.avg_earning_assets,
                   avg_interest_bearing_liabilities=d.avg_interest_bearing_liabilities,
                   nim=d.nim, spread=d.spread, calculated_at=d.calculated_at)


@strawberry.type(name="ReportingPeriod")
class ReportingPeriodGql:
    id: strawberry.ID
    label: str
    period_start: date
    period_end: date
    status: PeriodStatus

    @classmethod
    def from_dto(cls, d: dto.ReportingPeriodDTO) -> "ReportingPeriodGql":
        return cls(id=strawberry.ID(str(d.id)), label=d.label, period_start=d.period_start,
                   period_end=d.period_end, status=d.status)

    @strawberry.field
    def bank_metrics(self, info: Info) -> Optional[BankPeriodMetricsGql]:
        m = clients(info).finance.get_bank_metrics(uuid.UUID(str(self.id)))
        return BankPeriodMetricsGql.from_dto(m) if m else None

    @strawberry.field
    def facts(self, info: Info, product_type: Optional[ProductType] = None,
              sort: Optional[FactSortInput] = None) -> list[ProductPeriodFactGql]:
        sort_dto = SortDTO(field=sort.field.value, direction=sort.direction) if sort else None
        items = clients(info).finance.get_period_facts(uuid.UUID(str(self.id)), None, product_type, sort_dto)
        return [ProductPeriodFactGql.from_dto(f) for f in items]


@strawberry.type(name="ProductPeriodFact")
class ProductPeriodFactGql:
    id: strawberry.ID
    avg_balance: Decimal
    interest_amount: Decimal
    avg_rate: Decimal
    new_volume: Decimal
    product_id: strawberry.Private[uuid.UUID]
    period_id: strawberry.Private[uuid.UUID]

    @classmethod
    def from_dto(cls, d: dto.ProductPeriodFactDTO) -> "ProductPeriodFactGql":
        return cls(id=strawberry.ID(str(d.id)), avg_balance=d.avg_balance, interest_amount=d.interest_amount,
                   avg_rate=d.avg_rate, new_volume=d.new_volume, product_id=d.product_id, period_id=d.period_id)

    @strawberry.field
    def product(self, info: Info) -> ProductGql:
        return ProductGql.from_dto(clients(info).rate_policy.get_product(self.product_id))

    @strawberry.field
    def period(self, info: Info) -> ReportingPeriodGql:
        return ReportingPeriodGql.from_dto(clients(info).finance.get_period(self.period_id))


@strawberry.type(name="ScenarioRateChange")
class ScenarioRateChangeGql:
    base_balance: Decimal
    current_rate: Decimal
    new_rate: Decimal
    volume_change_pct: Decimal
    product_id: strawberry.Private[uuid.UUID]

    @strawberry.field
    def product(self, info: Info) -> ProductGql:
        return ProductGql.from_dto(clients(info).rate_policy.get_product(self.product_id))


@strawberry.type(name="ScenarioResult")
class ScenarioResultGql:
    metric: ImpactMetric
    base_value: Decimal
    projected_value: Decimal
    delta: Decimal
    delta_pct: Optional[Decimal]
    product_id: strawberry.Private[Optional[uuid.UUID]]

    @classmethod
    def from_dto(cls, d: dto.ScenarioResultDTO) -> "ScenarioResultGql":
        return cls(metric=d.metric, base_value=d.base_value, projected_value=d.projected_value,
                   delta=d.delta, delta_pct=d.delta_pct, product_id=d.product_id)

    @strawberry.field(description="null – показатель по банку в целом")
    def product(self, info: Info) -> Optional[ProductGql]:
        if self.product_id is None:
            return None
        return ProductGql.from_dto(clients(info).rate_policy.get_product(self.product_id))


@strawberry.type(name="ImpactPreview", description="Оценка влияния без сохранения сценария")
class ImpactPreviewGql:
    horizon_months: int
    results: list[ScenarioResultGql]
    nii_delta: Decimal
    nim_delta: Decimal


@strawberry.type(name="ImpactScenario")
class ImpactScenarioGql:
    id: strawberry.ID
    name: str
    scenario_type: ScenarioType
    status: ScenarioStatus
    horizon_months: int
    nii_delta: Optional[Decimal] = strawberry.field(description="Изменение ЧПД по банку за горизонт")
    created_at: datetime
    calculated_at: Optional[datetime]
    base_period_id: strawberry.Private[uuid.UUID]
    compare_period_id: strawberry.Private[Optional[uuid.UUID]]
    proposal_id: strawberry.Private[Optional[uuid.UUID]]
    author_id: strawberry.Private[uuid.UUID]

    @classmethod
    def from_dto(cls, d: dto.ScenarioDTO) -> "ImpactScenarioGql":
        return cls(id=strawberry.ID(str(d.id)), name=d.name, scenario_type=d.scenario_type, status=d.status,
                   horizon_months=d.horizon_months, nii_delta=d.nii_delta, created_at=d.created_at,
                   calculated_at=d.calculated_at, base_period_id=d.base_period_id,
                   compare_period_id=d.compare_period_id, proposal_id=d.proposal_id, author_id=d.author_id)

    @property
    def uid(self) -> uuid.UUID:
        return uuid.UUID(str(self.id))

    @strawberry.field
    def base_period(self, info: Info) -> ReportingPeriodGql:
        return ReportingPeriodGql.from_dto(clients(info).finance.get_period(self.base_period_id))

    @strawberry.field
    def compare_period(self, info: Info) -> Optional[ReportingPeriodGql]:
        if self.compare_period_id is None:
            return None
        return ReportingPeriodGql.from_dto(clients(info).finance.get_period(self.compare_period_id))

    @strawberry.field
    def author(self, info: Info) -> UserGql:
        return _user(info, self.author_id)

    @strawberry.field
    def proposal(self, info: Info) -> Optional[RateChangeProposalGql]:
        return _visible_proposal(info, self.proposal_id)

    @strawberry.field
    def rate_changes(self, info: Info) -> list[ScenarioRateChangeGql]:
        return [ScenarioRateChangeGql(base_balance=c.base_balance, current_rate=c.current_rate,
                                      new_rate=c.new_rate, volume_change_pct=c.volume_change_pct,
                                      product_id=c.product_id)
                for c in clients(info).analysis.list_rate_changes(self.uid)]

    @strawberry.field
    def results(self, info: Info, product_id: Optional[strawberry.ID] = None) -> list[ScenarioResultGql]:
        items = clients(info).analysis.list_results(self.uid, parse_optional_id(product_id, "productId"))
        return [ScenarioResultGql.from_dto(r) for r in items]


@strawberry.type(name="MonitoringRule")
class MonitoringRuleGql:
    id: strawberry.ID
    name: str
    rule_type: RuleType
    comparison: Comparison
    threshold: Decimal
    severity: Severity
    is_active: bool
    product_id: strawberry.Private[Optional[uuid.UUID]]
    created_by_id: strawberry.Private[uuid.UUID]

    @classmethod
    def from_dto(cls, d: dto.RuleDTO) -> "MonitoringRuleGql":
        return cls(id=strawberry.ID(str(d.id)), name=d.name, rule_type=d.rule_type, comparison=d.comparison,
                   threshold=d.threshold, severity=d.severity, is_active=d.is_active,
                   product_id=d.product_id, created_by_id=d.created_by)

    @strawberry.field
    def product(self, info: Info) -> Optional[ProductGql]:
        if self.product_id is None:
            return None
        return ProductGql.from_dto(clients(info).rate_policy.get_product(self.product_id))

    @strawberry.field
    def created_by(self, info: Info) -> UserGql:
        return _user(info, self.created_by_id)

    @strawberry.field(description="Текущее значение контролируемой величины")
    def current_value(self, info: Info) -> Optional[Decimal]:
        return clients(info).monitoring.get_rule_status(uuid.UUID(str(self.id))).current_value

    @strawberry.field
    def is_violated(self, info: Info) -> bool:
        return clients(info).monitoring.get_rule_status(uuid.UUID(str(self.id))).is_violated


@strawberry.type(name="Alert")
class AlertGql:
    id: strawberry.ID
    detected_value: Decimal
    threshold: Decimal
    severity: Severity
    message: str
    status: AlertStatus
    detected_at: datetime
    acknowledged_at: Optional[datetime]
    rule_id: strawberry.Private[uuid.UUID]
    product_id: strawberry.Private[Optional[uuid.UUID]]
    acknowledged_by_id: strawberry.Private[Optional[uuid.UUID]]

    @classmethod
    def from_dto(cls, d: dto.AlertDTO) -> "AlertGql":
        return cls(id=strawberry.ID(str(d.id)), detected_value=d.detected_value, threshold=d.threshold,
                   severity=d.severity, message=d.message, status=d.status, detected_at=d.detected_at,
                   acknowledged_at=d.acknowledged_at, rule_id=d.rule_id, product_id=d.product_id,
                   acknowledged_by_id=d.acknowledged_by)

    @strawberry.field
    def rule(self, info: Info) -> MonitoringRuleGql:
        return MonitoringRuleGql.from_dto(clients(info).monitoring.get_rule(self.rule_id))

    @strawberry.field
    def product(self, info: Info) -> Optional[ProductGql]:
        if self.product_id is None:
            return None
        return ProductGql.from_dto(clients(info).rate_policy.get_product(self.product_id))

    @strawberry.field
    def acknowledged_by(self, info: Info) -> Optional[UserGql]:
        return _optional_user(info, self.acknowledged_by_id)


@strawberry.type(name="Notification")
class NotificationGql:
    id: strawberry.ID
    event_type: str
    title: str
    body: str
    is_read: bool
    created_at: datetime
    recipient_id: strawberry.Private[uuid.UUID]
    alert_id: strawberry.Private[Optional[uuid.UUID]]

    @classmethod
    def from_dto(cls, d: dto.NotificationDTO) -> "NotificationGql":
        return cls(id=strawberry.ID(str(d.id)), event_type=d.event_type, title=d.title, body=d.body,
                   is_read=d.is_read, created_at=d.created_at, recipient_id=d.recipient_id, alert_id=d.alert_id)

    @strawberry.field
    def recipient(self, info: Info) -> UserGql:
        return _user(info, self.recipient_id)

    @strawberry.field
    def alert(self, info: Info) -> Optional[AlertGql]:
        if self.alert_id is None:
            return None
        return AlertGql.from_dto(clients(info).monitoring.get_alert(self.alert_id))


@strawberry.type(name="ProductRateOverview")
class ProductRateOverviewGql:
    product: ProductGql
    current_rate: Optional[Decimal]
    benchmark_code: str
    benchmark_value: Optional[Decimal]
    spread: Optional[Decimal]


@strawberry.type(name="RatePolicyDashboard")
class RatePolicyDashboardGql:
    on_date: date

    @strawberry.field
    def products(self, info: Info) -> list[ProductRateOverviewGql]:
        return [ProductRateOverviewGql(product=ProductGql.from_dto(o.product), current_rate=o.current_rate,
                                       benchmark_code=o.product.benchmark_code,
                                       benchmark_value=o.benchmark_value, spread=o.spread)
                for o in clients(info).rate_policy.get_rate_overview(self.on_date)]

    @strawberry.field
    def benchmarks(self, info: Info) -> list[MarketIndicatorGql]:
        return [MarketIndicatorGql.from_dto(i) for i in clients(info).market.list_indicators()]

    @strawberry.field
    def latest_period(self, info: Info) -> Optional[ReportingPeriodGql]:
        p = clients(info).finance.get_latest_closed_period()
        return ReportingPeriodGql.from_dto(p) if p else None

    @strawberry.field
    def pending_proposals(self, info: Info) -> list[RateChangeProposalGql]:
        items = clients(info).rate_policy.list_proposals(ProposalFilterDTO(status=dto.ProposalStatus.SUBMITTED),
                                                         viewer=actor(info))
        return [RateChangeProposalGql.from_dto(p) for p in items]

    @strawberry.field
    def open_alerts(self, info: Info) -> list[AlertGql]:
        items = clients(info).monitoring.list_alerts(dto.AlertFilterDTO(status=dto.AlertStatus.OPEN))
        return [AlertGql.from_dto(a) for a in items]


@strawberry.type(name="IndicatorStatistics")
class IndicatorStatisticsGql:
    count: int
    min_value: Optional[Decimal]
    max_value: Optional[Decimal]
    avg_value: Optional[Decimal]
    first_value: Optional[Decimal]
    last_value: Optional[Decimal]
    change: Optional[Decimal] = strawberry.field(description="Изменение за интервал, п. п.")


@strawberry.type(name="StatusCount")
class StatusCountGql:
    status: str
    count: int


def _counts(items) -> list[StatusCountGql]:
    return [StatusCountGql(status=c.status, count=c.count) for c in items]


@strawberry.type(name="ProposalStatistics")
class ProposalStatisticsGql:
    total: int
    by_status: list[StatusCountGql]
    approval_rate: Optional[Decimal] = strawberry.field(description="Доля утвержденных среди рассмотренных, %")
    avg_approved_rate_change: Optional[Decimal] = strawberry.field(
        description="Среднее изменение ставки в утвержденных предложениях, п. п.")
    expected_nii_delta: Decimal = strawberry.field(
        description="Суммарное ожидаемое изменение ЧПД по предложениям на рассмотрении и утвержденным")

    @classmethod
    def from_dto(cls, d: dto.ProposalStatsDTO) -> "ProposalStatisticsGql":
        return cls(total=d.total, by_status=_counts(d.by_status), approval_rate=d.approval_rate,
                   avg_approved_rate_change=d.avg_approved_rate_change, expected_nii_delta=d.expected_nii_delta)


@strawberry.type(name="PortfolioGroup")
class PortfolioGroupGql:
    product_type: ProductType
    product_count: int
    total_balance: Decimal
    total_interest: Decimal
    weighted_avg_rate: Decimal
    balance_share_pct: Decimal


@strawberry.type(name="PortfolioSummary")
class PortfolioSummaryGql:
    groups: list[PortfolioGroupGql]
    total_balance: Decimal
    net_interest_income: Decimal
    period_id: strawberry.Private[uuid.UUID]

    @strawberry.field
    def period(self, info: Info) -> ReportingPeriodGql:
        return ReportingPeriodGql.from_dto(clients(info).finance.get_period(self.period_id))


@strawberry.type(name="MetricsTrendPoint")
class MetricsTrendPointGql:
    label: str
    net_interest_income: Decimal
    nim: Decimal
    spread: Decimal
    nii_change: Optional[Decimal] = strawberry.field(description="Изменение ЧПД к предыдущему периоду, BYN")
    nii_change_pct: Optional[Decimal] = strawberry.field(description="Изменение ЧПД к предыдущему периоду, %")
    nim_change: Optional[Decimal] = strawberry.field(description="Изменение ЧПМ к предыдущему периоду, п. п.")


@strawberry.type(name="AlertStatistics")
class AlertStatisticsGql:
    total: int
    by_status: list[StatusCountGql]
    by_severity: list[StatusCountGql]
    open_critical: int = strawberry.field(description="Незакрытые критические сигналы")

