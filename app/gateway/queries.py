from datetime import date
from decimal import Decimal
from typing import Annotated, Optional

import strawberry
from strawberry.types import Info

from app.clients.dto import (AlertFilterDTO, ProductFilterDTO, ProposalFilterDTO, RateChangeDTO,
                             ScenarioFilterDTO, SortDTO)
from app.gateway.context import actor, bearer_token, clients
from app.gateway.permissions import AUTHENTICATED, allowed
from app.gateway.enums import UserRole
from app.gateway.inputs import (AlertFilterInput, AlertSortInput, ImpactPreviewInput, ProductFilterInput,
                                ProductSortInput, ProposalFilterInput, ProposalSortInput, ScenarioFilterInput,
                                ScenarioSortInput)
from app.gateway.types import (AlertGql, AlertStatisticsGql, ImpactPreviewGql, ImpactScenarioGql,
                               MarketIndicatorGql, MetricsTrendPointGql, MonitoringRuleGql, NotificationGql,
                               PortfolioGroupGql, PortfolioSummaryGql, ProductGql, ProposalStatisticsGql,
                               RateChangeProposalGql, RatePolicyDashboardGql, ReportingPeriodGql,
                               ScenarioResultGql, SessionGql, UserGql, _counts)
from app.shared.ids import parse_id, parse_optional_id


def to_sort(sort) -> Optional[SortDTO]:
    return SortDTO(field=sort.field.value, direction=sort.direction) if sort else None


def proposal_filter(f: Optional[ProposalFilterInput]) -> ProposalFilterDTO:
    f = f or ProposalFilterInput()
    return ProposalFilterDTO(status=f.status, product_id=parse_optional_id(f.product_id, "productId"),
                             author_id=parse_optional_id(f.author_id, "authorId"), product_type=f.product_type,
                             direction=f.direction, created_from=f.created_from, created_to=f.created_to,
                             effective_from=f.effective_from, effective_to=f.effective_to)


@strawberry.type
class Query:
    @strawberry.field(permission_classes=AUTHENTICATED)
    def user(self, info: Info, id: strawberry.ID) -> Optional[UserGql]:
        return UserGql.from_dto(clients(info).users.get_user(parse_id(id)))

    @strawberry.field(permission_classes=allowed("users"))
    def users(self, info: Info, role: Optional[UserRole] = None) -> list[UserGql]:
        return [UserGql.from_dto(u) for u in clients(info).users.list_users(role)]

    @strawberry.field(permission_classes=AUTHENTICATED, description="Текущий пользователь (по JWT)")
    def me(self, info: Info) -> UserGql:
        return UserGql.from_dto(clients(info).users.get_user(actor(info).user_id))

    @strawberry.field(permission_classes=AUTHENTICATED,
                      description="Активные сессии: свои; администратор – любого пользователя")
    def active_sessions(self, info: Info, user_id: Optional[strawberry.ID] = None) -> list[SessionGql]:
        items = clients(info).auth.list_sessions(bearer_token(info) or "", parse_optional_id(user_id, "userId"))
        return [SessionGql.from_dto(x) for x in items]

    @strawberry.field(permission_classes=AUTHENTICATED)
    def market_indicators(self, info: Info) -> list[MarketIndicatorGql]:
        return [MarketIndicatorGql.from_dto(i) for i in clients(info).market.list_indicators()]

    @strawberry.field(permission_classes=AUTHENTICATED)
    def market_indicator(self, info: Info, code: str) -> Optional[MarketIndicatorGql]:
        return MarketIndicatorGql.from_dto(clients(info).market.get_indicator(code))

    @strawberry.field(permission_classes=AUTHENTICATED)
    def products(self, info: Info, filter: Optional[ProductFilterInput] = None,
                 sort: Optional[ProductSortInput] = None) -> list[ProductGql]:
        f = filter or ProductFilterInput()
        flt = ProductFilterDTO(product_type=f.product_type, client_segment=f.client_segment,
                               currency=f.currency, active_only=f.active_only is not False, search=f.search)
        return [ProductGql.from_dto(p) for p in clients(info).rate_policy.list_products(flt, to_sort(sort))]

    @strawberry.field(permission_classes=AUTHENTICATED)
    def product(self, info: Info, id: strawberry.ID) -> Optional[ProductGql]:
        return ProductGql.from_dto(clients(info).rate_policy.get_product(parse_id(id)))

    @strawberry.field(permission_classes=AUTHENTICATED)
    def rate_proposals(self, info: Info, filter: Optional[ProposalFilterInput] = None,
                       sort: Optional[ProposalSortInput] = None) -> list[RateChangeProposalGql]:
        items = clients(info).rate_policy.list_proposals(proposal_filter(filter), to_sort(sort), viewer=actor(info))
        return [RateChangeProposalGql.from_dto(p) for p in items]

    @strawberry.field(permission_classes=AUTHENTICATED,
                      description="Статистика предложений: количество по статусам, доля утвержденных, "
                                  "средний шаг изменения и ожидаемое изменение ЧПД")
    def proposal_statistics(self, info: Info, filter: Optional[ProposalFilterInput] = None) -> ProposalStatisticsGql:
        st = clients(info).rate_policy.proposal_statistics(proposal_filter(filter), viewer=actor(info))
        return ProposalStatisticsGql.from_dto(st)

    @strawberry.field(permission_classes=AUTHENTICATED)
    def rate_proposal(self, info: Info, id: strawberry.ID) -> Optional[RateChangeProposalGql]:
        return RateChangeProposalGql.from_dto(clients(info).rate_policy.get_proposal(parse_id(id), actor(info)))

    @strawberry.field(permission_classes=AUTHENTICATED)
    def reporting_periods(self, info: Info) -> list[ReportingPeriodGql]:
        return [ReportingPeriodGql.from_dto(p) for p in clients(info).finance.list_periods()]

    @strawberry.field(permission_classes=AUTHENTICATED)
    def reporting_period(self, info: Info, id: strawberry.ID) -> Optional[ReportingPeriodGql]:
        return ReportingPeriodGql.from_dto(clients(info).finance.get_period(parse_id(id)))

    @strawberry.field(permission_classes=AUTHENTICATED,
                      description="Структура портфеля за период по типам продуктов (агрегация)")
    def portfolio_summary(self, info: Info, period_id: strawberry.ID) -> PortfolioSummaryGql:
        d = clients(info).finance.portfolio_summary(parse_id(period_id, "periodId"))
        return PortfolioSummaryGql(
            groups=[PortfolioGroupGql(product_type=g.product_type, product_count=g.product_count,
                                      total_balance=g.total_balance, total_interest=g.total_interest,
                                      weighted_avg_rate=g.weighted_avg_rate, balance_share_pct=g.balance_share_pct)
                    for g in d.groups],
            total_balance=d.total_balance, net_interest_income=d.net_interest_income, period_id=d.period_id)

    @strawberry.field(permission_classes=AUTHENTICATED,
                      description="Динамика ЧПД, ЧПМ и спреда по закрытым периодам")
    def metrics_trend(self, info: Info,
                      date_from: Annotated[Optional[date], strawberry.argument(name="from")] = None,
                      date_to: Annotated[Optional[date], strawberry.argument(name="to")] = None,
                      ) -> list[MetricsTrendPointGql]:
        return [MetricsTrendPointGql(label=p.label, net_interest_income=p.net_interest_income, nim=p.nim,
                                     spread=p.spread, nii_change=p.nii_change, nii_change_pct=p.nii_change_pct,
                                     nim_change=p.nim_change)
                for p in clients(info).finance.metrics_trend(date_from, date_to)]

    @strawberry.field(permission_classes=AUTHENTICATED)
    def impact_scenarios(self, info: Info, filter: Optional[ScenarioFilterInput] = None,
                         sort: Optional[ScenarioSortInput] = None) -> list[ImpactScenarioGql]:
        f = filter or ScenarioFilterInput()
        flt = ScenarioFilterDTO(scenario_type=f.scenario_type, status=f.status,
                                proposal_id=parse_optional_id(f.proposal_id, "proposalId"))
        return [ImpactScenarioGql.from_dto(s) for s in clients(info).analysis.list_scenarios(flt, to_sort(sort))]

    @strawberry.field(permission_classes=AUTHENTICATED)
    def impact_scenario(self, info: Info, id: strawberry.ID) -> Optional[ImpactScenarioGql]:
        return ImpactScenarioGql.from_dto(clients(info).analysis.get_scenario(parse_id(id)))

    @strawberry.field(permission_classes=AUTHENTICATED,
                      description="Быстрая оценка влияния изменения ставок без сохранения (С4)")
    def impact_preview(self, info: Info, input: ImpactPreviewInput) -> ImpactPreviewGql:
        changes = [RateChangeDTO(product_id=parse_id(c.product_id, "productId"), new_rate=c.new_rate,
                                 volume_change_pct=c.volume_change_pct if c.volume_change_pct is not None
                                 else Decimal("0"))
                   for c in input.changes]
        p = clients(info).analysis.preview(parse_id(input.base_period_id, "basePeriodId"),
                                           input.horizon_months, changes)
        return ImpactPreviewGql(horizon_months=p.horizon_months,
                                results=[ScenarioResultGql.from_dto(r) for r in p.results],
                                nii_delta=p.nii_delta, nim_delta=p.nim_delta)

    @strawberry.field(permission_classes=AUTHENTICATED)
    def monitoring_rules(self, info: Info, active_only: Optional[bool] = True) -> list[MonitoringRuleGql]:
        return [MonitoringRuleGql.from_dto(r) for r in clients(info).monitoring.list_rules(active_only is not False)]

    @strawberry.field(permission_classes=AUTHENTICATED)
    def alerts(self, info: Info, filter: Optional[AlertFilterInput] = None,
               sort: Optional[AlertSortInput] = None) -> list[AlertGql]:
        f = filter or AlertFilterInput()
        flt = AlertFilterDTO(status=f.status, severity=f.severity,
                             product_id=parse_optional_id(f.product_id, "productId"),
                             detected_from=f.detected_from, detected_to=f.detected_to)
        return [AlertGql.from_dto(a) for a in clients(info).monitoring.list_alerts(flt, to_sort(sort))]

    @strawberry.field(permission_classes=AUTHENTICATED,
                      description="Количество сигналов по статусам и критичности")
    def alert_statistics(self, info: Info) -> AlertStatisticsGql:
        st = clients(info).monitoring.alert_statistics()
        return AlertStatisticsGql(total=st.total, by_status=_counts(st.by_status),
                                  by_severity=_counts(st.by_severity), open_critical=st.open_critical)

    @strawberry.field(permission_classes=AUTHENTICATED)
    def notifications(self, info: Info, unread_only: Optional[bool] = False) -> list[NotificationGql]:
        items = clients(info).monitoring.list_notifications(actor(info).user_id, bool(unread_only))
        return [NotificationGql.from_dto(n) for n in items]

    @strawberry.field(permission_classes=AUTHENTICATED,
                      description="Сводная панель процентной политики (С9)")
    def rate_policy_dashboard(self, info: Info, on_date: Optional[date] = None) -> RatePolicyDashboardGql:
        return RatePolicyDashboardGql(on_date=on_date or date.today())
