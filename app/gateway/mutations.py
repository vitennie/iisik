from decimal import Decimal

import strawberry
from strawberry.types import Info

from app.clients.dto import RateChangeDTO
from app.gateway.context import actor, bearer_token, clients
from app.gateway.inputs import (CreateMonitoringRuleInput, CreateRateProposalInput, DecideRateProposalInput,
                                LoadPeriodFactsInput, LoginInput, RecordIndicatorValueInput, RegisterUserInput,
                                ReviseRateProposalInput, RunForecastInput, RunRetrospectiveInput)
from app.gateway.permissions import AUTHENTICATED, allowed
from app.gateway.types import (AlertGql, AuthPayloadGql, ImpactScenarioGql, IndicatorValueGql, MonitoringRuleGql,
                               NotificationGql, RateChangeProposalGql, ReportingPeriodGql, UserGql)
from app.services.financial_metrics.service import FactInput
from app.shared.ids import parse_id, parse_optional_id


@strawberry.type
class Mutation:
    @strawberry.mutation(description="Вход в систему: auth-service проверяет пароль, создает сессию "
                                     "в Redis и выдает JWT. Единственная операция без токена")
    def login(self, info: Info, input: LoginInput) -> AuthPayloadGql:
        request = info.context["request"]
        result = clients(info).auth.login(input.login, input.password,
                                          request.client.host if request.client else "",
                                          request.headers.get("user-agent", ""))
        return AuthPayloadGql.from_dto(result)

    @strawberry.mutation(permission_classes=AUTHENTICATED,
                         description="Выход: сессия удаляется из Redis, JWT перестает действовать")
    def logout(self, info: Info) -> bool:
        clients(info).auth.logout(bearer_token(info) or "")
        return True

    @strawberry.mutation(permission_classes=allowed("registerUser"),
                         description="Регистрация пользователя (администратор)")
    def register_user(self, info: Info, input: RegisterUserInput) -> UserGql:
        u = clients(info).auth.register(bearer_token(info) or "", input.login, input.password, input.full_name,
                                        input.email, input.role, input.department)
        return UserGql.from_dto(u)

    @strawberry.mutation(permission_classes=allowed("setUserActive"),
                         description="Блокировка или разблокировка пользователя (администратор); "
                                     "при блокировке все его сессии завершаются")
    def set_user_active(self, info: Info, user_id: strawberry.ID, is_active: bool) -> UserGql:
        u = clients(info).auth.set_user_active(bearer_token(info) or "", parse_id(user_id, "userId"), is_active)
        return UserGql.from_dto(u)

    @strawberry.mutation(permission_classes=AUTHENTICATED,
                         description="Завершение сессии (своей; администратор – любой)")
    def revoke_session(self, info: Info, session_id: strawberry.ID) -> bool:
        clients(info).auth.revoke_session(bearer_token(info) or "", str(session_id))
        return True

    @strawberry.mutation(permission_classes=allowed("recordIndicatorValue"),
                         description="С1. Загрузка значения рыночного индикатора")
    def record_indicator_value(self, info: Info, input: RecordIndicatorValueInput) -> IndicatorValueGql:
        v = clients(info).market.record_value(actor(info), input.indicator_code, input.value_date, input.value)
        return IndicatorValueGql.from_dto(v)

    @strawberry.mutation(permission_classes=allowed("loadPeriodFacts"),
                         description="С2. Загрузка фактических данных портфеля за период")
    def load_period_facts(self, info: Info, input: LoadPeriodFactsInput) -> ReportingPeriodGql:
        facts = [FactInput(product_id=parse_id(f.product_id, "productId"), avg_balance=f.avg_balance,
                           interest_amount=f.interest_amount, avg_rate=f.avg_rate, new_volume=f.new_volume)
                 for f in input.facts]
        p = clients(info).finance.load_period_facts(actor(info), input.period_label, input.period_start,
                                                    input.period_end, facts)
        return ReportingPeriodGql.from_dto(p)

    @strawberry.mutation(permission_classes=allowed("closeReportingPeriod"),
                         description="С2. Расчет показателей и закрытие отчетного периода")
    def close_reporting_period(self, info: Info, period_id: strawberry.ID) -> ReportingPeriodGql:
        p = clients(info).finance.close_period(actor(info), parse_id(period_id, "periodId"))
        return ReportingPeriodGql.from_dto(p)

    @strawberry.mutation(permission_classes=allowed("createRateProposal"),
                         description="С3. Подготовка предложения об изменении ставки")
    def create_rate_proposal(self, info: Info, input: CreateRateProposalInput) -> RateChangeProposalGql:
        p = clients(info).rate_policy.create_proposal(actor(info), parse_id(input.product_id, "productId"),
                                                      input.proposed_rate, input.effective_from, input.justification)
        return RateChangeProposalGql.from_dto(p)

    @strawberry.mutation(permission_classes=allowed("reviseRateProposal"),
                         description="С3. Доработка черновика или отклоненного предложения")
    def revise_rate_proposal(self, info: Info, input: ReviseRateProposalInput) -> RateChangeProposalGql:
        p = clients(info).rate_policy.revise_proposal(actor(info), parse_id(input.proposal_id, "proposalId"),
                                                      input.proposed_rate, input.effective_from, input.justification)
        return RateChangeProposalGql.from_dto(p)

    @strawberry.mutation(permission_classes=allowed("runForecastAnalysis"),
                         description="С4. Расчет и сохранение прогнозного сценария влияния")
    def run_forecast_analysis(self, info: Info, input: RunForecastInput) -> ImpactScenarioGql:
        changes = [RateChangeDTO(product_id=parse_id(c.product_id, "productId"), new_rate=c.new_rate,
                                 volume_change_pct=c.volume_change_pct if c.volume_change_pct is not None
                                 else Decimal("0"))
                   for c in input.changes]
        sc = clients(info).analysis.run_forecast(actor(info), input.name, parse_id(input.base_period_id,
                                                 "basePeriodId"), input.horizon_months, changes,
                                                 parse_optional_id(input.proposal_id, "proposalId"))
        return ImpactScenarioGql.from_dto(sc)

    @strawberry.mutation(permission_classes=allowed("submitRateProposal"),
                         description="С5. Направление предложения на рассмотрение КУАП")
    def submit_rate_proposal(self, info: Info, proposal_id: strawberry.ID) -> RateChangeProposalGql:
        p = clients(info).rate_policy.submit_proposal(actor(info), parse_id(proposal_id, "proposalId"))
        return RateChangeProposalGql.from_dto(p)

    @strawberry.mutation(permission_classes=allowed("decideRateProposal"),
                         description="С6. Решение КУАП по предложению (утвердить / отклонить)")
    def decide_rate_proposal(self, info: Info, input: DecideRateProposalInput) -> RateChangeProposalGql:
        p = clients(info).rate_policy.decide_proposal(actor(info), parse_id(input.proposal_id, "proposalId"),
                                                      input.decision, input.comment)
        return RateChangeProposalGql.from_dto(p)

    @strawberry.mutation(permission_classes=allowed("createMonitoringRule"),
                         description="С7. Создание правила мониторинга")
    def create_monitoring_rule(self, info: Info, input: CreateMonitoringRuleInput) -> MonitoringRuleGql:
        r = clients(info).monitoring.create_rule(actor(info), input.name, input.rule_type,
                                                 parse_optional_id(input.product_id, "productId"),
                                                 input.comparison, input.threshold, input.severity)
        return MonitoringRuleGql.from_dto(r)

    @strawberry.mutation(permission_classes=allowed("acknowledgeAlert"),
                         description="С7. Подтверждение сигнала отклонения риск-менеджером")
    def acknowledge_alert(self, info: Info, alert_id: strawberry.ID) -> AlertGql:
        return AlertGql.from_dto(clients(info).monitoring.acknowledge_alert(actor(info),
                                                                            parse_id(alert_id, "alertId")))

    @strawberry.mutation(permission_classes=allowed("runRetrospectiveAnalysis"),
                         description="С8. Ретроспективный анализ влияния принятого решения")
    def run_retrospective_analysis(self, info: Info, input: RunRetrospectiveInput) -> ImpactScenarioGql:
        sc = clients(info).analysis.run_retrospective(actor(info), input.name,
                                                      parse_id(input.product_id, "productId"),
                                                      parse_id(input.period_before_id, "periodBeforeId"),
                                                      parse_id(input.period_after_id, "periodAfterId"))
        return ImpactScenarioGql.from_dto(sc)

    @strawberry.mutation(permission_classes=AUTHENTICATED,
                         description="Отметка уведомления как прочитанного")
    def mark_notification_read(self, info: Info, notification_id: strawberry.ID) -> NotificationGql:
        n = clients(info).monitoring.mark_notification_read(actor(info), parse_id(notification_id, "notificationId"))
        return NotificationGql.from_dto(n)
