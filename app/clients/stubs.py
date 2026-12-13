from __future__ import annotations

import logging
import uuid
from datetime import date
from decimal import Decimal
from typing import Callable, Optional, Sequence

from app.clients.dto import (
    AlertDTO, AlertFilterDTO, AlertStatsDTO, BankPeriodMetricsDTO, DecisionDTO, ImpactPreviewDTO,
    IndicatorStatsDTO, IndicatorValueDTO, MarketIndicatorDTO, MetricsTrendPointDTO, NotificationDTO,
    PortfolioSummaryDTO, ProductDTO, ProductFilterDTO, ProductPeriodFactDTO, ProductRateDTO,
    ProductRateOverviewDTO, ProposalDTO, ProposalFilterDTO, ProposalStatsDTO, RateChangeDTO, RateVersionDTO,
    ReportingPeriodDTO, RuleDTO, RuleStatusDTO, ScenarioDTO, ScenarioFilterDTO,
    ScenarioRateChangeDTO, ScenarioResultDTO, ScenarioSummaryDTO, SortDTO,
)
from app.clients.interfaces import (
    FinancialMetricsClient, ImpactAnalysisClient, MarketDataClient, MonitoringClient,
    RatePolicyClient,
)
from app.shared.enums import Comparison, DecisionType, ProductKind, RuleType, Severity
from app.shared.security import Actor
from app.shared.errors import DomainError, ServiceUnavailableError

log = logging.getLogger("ratemon.stubs")


class _LocalStub:
    service_name = "unknown"

    def __init__(self, provider: Callable[[], Optional[object]]):
        self._provider = provider

    def _call(self, method: str, *args, **kwargs):
        target = self._provider()
        if target is None:
            raise ServiceUnavailableError(self.service_name, "сервис не отвечает")
        log.debug("stub call %s.%s", self.service_name, method)
        try:
            return getattr(target, method)(*args, **kwargs)
        except DomainError:
            raise
        except Exception as exc:
            log.exception("Ошибка при вызове %s.%s", self.service_name, method)
            raise ServiceUnavailableError(self.service_name, type(exc).__name__) from exc


class MarketDataStub(_LocalStub, MarketDataClient):
    service_name = "market-data-service"

    def list_indicators(self) -> list[MarketIndicatorDTO]:
        return self._call("list_indicators")

    def get_indicator(self, code: str) -> MarketIndicatorDTO:
        return self._call("get_indicator", code)

    def get_latest_value(self, code: str, on_date: date) -> Optional[IndicatorValueDTO]:
        return self._call("get_latest_value", code, on_date)

    def list_values(self, code: str, date_from: date, date_to: date) -> list[IndicatorValueDTO]:
        return self._call("list_values", code, date_from, date_to)

    def get_statistics(self, code: str, date_from: date, date_to: date) -> IndicatorStatsDTO:
        return self._call("get_statistics", code, date_from, date_to)

    def record_value(self, actor: Actor, code: str, value_date: date, value: Decimal) -> IndicatorValueDTO:
        return self._call("record_value", actor, code, value_date, value)


class RatePolicyStub(_LocalStub, RatePolicyClient):
    service_name = "rate-policy-service"

    def list_products(self, flt: ProductFilterDTO = ProductFilterDTO(), sort: Optional[SortDTO] = None,
                      on_date: Optional[date] = None,
                      ids: Optional[Sequence[uuid.UUID]] = None) -> list[ProductDTO]:
        return self._call("list_products", flt, sort, on_date, ids)

    def get_product(self, product_id: uuid.UUID) -> ProductDTO:
        return self._call("get_product", product_id)

    def get_products_by_ids(self, ids: Sequence[uuid.UUID]) -> list[ProductDTO]:
        return self._call("get_products_by_ids", ids)

    def get_current_rates(self, product_ids: Sequence[uuid.UUID], on_date: date) -> list[ProductRateDTO]:
        return self._call("get_current_rates", product_ids, on_date)

    def get_current_rate(self, product_id: uuid.UUID, on_date: date) -> Optional[RateVersionDTO]:
        return self._call("get_current_rate", product_id, on_date)

    def get_rate_history(self, product_id: uuid.UUID, date_from: Optional[date] = None,
                         date_to: Optional[date] = None) -> list[RateVersionDTO]:
        return self._call("get_rate_history", product_id, date_from, date_to)

    def get_spread_to_benchmark(self, product_id: uuid.UUID, on_date: date) -> Optional[Decimal]:
        return self._call("get_spread_to_benchmark", product_id, on_date)

    def get_rate_overview(self, on_date: date) -> list[ProductRateOverviewDTO]:
        return self._call("get_rate_overview", on_date)

    def list_proposals(self, flt: ProposalFilterDTO = ProposalFilterDTO(), sort: Optional[SortDTO] = None,
                       viewer: Optional[Actor] = None) -> list[ProposalDTO]:
        return self._call("list_proposals", flt, sort, viewer)

    def proposal_statistics(self, flt: ProposalFilterDTO = ProposalFilterDTO(),
                            viewer: Optional[Actor] = None) -> ProposalStatsDTO:
        return self._call("proposal_statistics", flt, viewer)

    def get_proposal(self, proposal_id: uuid.UUID, viewer: Optional[Actor] = None) -> ProposalDTO:
        return self._call("get_proposal", proposal_id, viewer)

    def list_decisions(self, proposal_id: uuid.UUID) -> list[DecisionDTO]:
        return self._call("list_decisions", proposal_id)

    def create_proposal(self, actor: Actor, product_id: uuid.UUID, proposed_rate: Decimal,
                        effective_from: date, justification: str) -> ProposalDTO:
        return self._call("create_proposal", actor, product_id, proposed_rate, effective_from, justification)

    def revise_proposal(self, actor: Actor, proposal_id: uuid.UUID, proposed_rate: Optional[Decimal] = None,
                        effective_from: Optional[date] = None, justification: Optional[str] = None) -> ProposalDTO:
        return self._call("revise_proposal", actor, proposal_id, proposed_rate, effective_from, justification)

    def submit_proposal(self, actor: Actor, proposal_id: uuid.UUID) -> ProposalDTO:
        return self._call("submit_proposal", actor, proposal_id)

    def decide_proposal(self, actor: Actor, proposal_id: uuid.UUID, decision: DecisionType,
                        comment: Optional[str]) -> ProposalDTO:
        return self._call("decide_proposal", actor, proposal_id, decision, comment)


class FinancialMetricsStub(_LocalStub, FinancialMetricsClient):
    service_name = "financial-metrics-service"

    def list_periods(self) -> list[ReportingPeriodDTO]:
        return self._call("list_periods")

    def get_period(self, period_id: uuid.UUID) -> ReportingPeriodDTO:
        return self._call("get_period", period_id)

    def get_latest_closed_period(self) -> Optional[ReportingPeriodDTO]:
        return self._call("get_latest_closed_period")

    def get_period_facts(self, period_id: uuid.UUID, product_ids: Optional[Sequence[uuid.UUID]] = None,
                         product_type: Optional[ProductKind] = None,
                         sort: Optional[SortDTO] = None) -> list[ProductPeriodFactDTO]:
        return self._call("get_period_facts", period_id, product_ids, product_type, sort)

    def get_bank_metrics(self, period_id: uuid.UUID) -> Optional[BankPeriodMetricsDTO]:
        return self._call("get_bank_metrics", period_id)

    def portfolio_summary(self, period_id: uuid.UUID) -> PortfolioSummaryDTO:
        return self._call("portfolio_summary", period_id)

    def metrics_trend(self, date_from: Optional[date] = None,
                      date_to: Optional[date] = None) -> list[MetricsTrendPointDTO]:
        return self._call("metrics_trend", date_from, date_to)

    def load_period_facts(self, actor: Actor, label: str, period_start: date, period_end: date,
                          facts: Sequence) -> ReportingPeriodDTO:
        return self._call("load_period_facts", actor, label, period_start, period_end, facts)

    def close_period(self, actor: Actor, period_id: uuid.UUID) -> ReportingPeriodDTO:
        return self._call("close_period", actor, period_id)


class ImpactAnalysisStub(_LocalStub, ImpactAnalysisClient):
    service_name = "impact-analysis-service"

    def list_scenarios(self, flt: ScenarioFilterDTO = ScenarioFilterDTO(),
                       sort: Optional[SortDTO] = None) -> list[ScenarioDTO]:
        return self._call("list_scenarios", flt, sort)

    def get_scenario(self, scenario_id: uuid.UUID) -> ScenarioDTO:
        return self._call("get_scenario", scenario_id)

    def get_scenario_summary(self, scenario_id: uuid.UUID) -> ScenarioSummaryDTO:
        return self._call("get_scenario_summary", scenario_id)

    def list_rate_changes(self, scenario_id: uuid.UUID) -> list[ScenarioRateChangeDTO]:
        return self._call("list_rate_changes", scenario_id)

    def list_results(self, scenario_id: uuid.UUID, product_id: Optional[uuid.UUID] = None) -> list[ScenarioResultDTO]:
        return self._call("list_results", scenario_id, product_id)

    def preview(self, base_period_id: uuid.UUID, horizon_months: int,
                changes: Sequence[RateChangeDTO]) -> ImpactPreviewDTO:
        return self._call("preview", base_period_id, horizon_months, changes)

    def run_forecast(self, actor: Actor, name: str, base_period_id: uuid.UUID, horizon_months: int,
                     changes: Sequence[RateChangeDTO], proposal_id: Optional[uuid.UUID] = None) -> ScenarioDTO:
        return self._call("run_forecast", actor, name, base_period_id, horizon_months, changes, proposal_id)

    def run_retrospective(self, actor: Actor, name: str, product_id: uuid.UUID, period_before_id: uuid.UUID,
                          period_after_id: uuid.UUID) -> ScenarioDTO:
        return self._call("run_retrospective", actor, name, product_id, period_before_id, period_after_id)


class MonitoringStub(_LocalStub, MonitoringClient):
    service_name = "monitoring-service"

    def list_rules(self, active_only: bool = True) -> list[RuleDTO]:
        return self._call("list_rules", active_only)

    def get_rule(self, rule_id: uuid.UUID) -> RuleDTO:
        return self._call("get_rule", rule_id)

    def get_rule_status(self, rule_id: uuid.UUID) -> RuleStatusDTO:
        return self._call("get_rule_status", rule_id)

    def list_alerts(self, flt: AlertFilterDTO = AlertFilterDTO(), sort: Optional[SortDTO] = None) -> list[AlertDTO]:
        return self._call("list_alerts", flt, sort)

    def alert_statistics(self) -> AlertStatsDTO:
        return self._call("alert_statistics")

    def get_alert(self, alert_id: uuid.UUID) -> AlertDTO:
        return self._call("get_alert", alert_id)

    def list_notifications(self, recipient_id: uuid.UUID, unread_only: bool = False) -> list[NotificationDTO]:
        return self._call("list_notifications", recipient_id, unread_only)

    def create_rule(self, actor: Actor, name: str, rule_type: RuleType, product_id: Optional[uuid.UUID],
                    comparison: Comparison, threshold: Decimal, severity: Severity) -> RuleDTO:
        return self._call("create_rule", actor, name, rule_type, product_id, comparison, threshold, severity)

    def acknowledge_alert(self, actor: Actor, alert_id: uuid.UUID) -> AlertDTO:
        return self._call("acknowledge_alert", actor, alert_id)

    def mark_notification_read(self, actor: Actor, notification_id: uuid.UUID) -> NotificationDTO:
        return self._call("mark_notification_read", actor, notification_id)
