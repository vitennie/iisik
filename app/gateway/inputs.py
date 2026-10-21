from datetime import date
from decimal import Decimal
from typing import Optional

import strawberry

from app.gateway.enums import (AlertSortField, AlertStatus, ClientSegment, Comparison, DecisionType, FactSortField,
                               ProductSortField, ProductType, ProposalSortField, ProposalStatus,
                               RateChangeDirection, RuleType, ScenarioSortField, ScenarioStatus, ScenarioType,
                               Severity, SortDirection, UserRole)


@strawberry.input(name="ProductFilter")
class ProductFilterInput:
    product_type: Optional[ProductType] = None
    client_segment: Optional[ClientSegment] = None
    currency: Optional[str] = None
    active_only: Optional[bool] = True
    search: Optional[str] = strawberry.field(default=None, description="Подстрока в коде или наименовании")


@strawberry.input(name="ProposalFilter")
class ProposalFilterInput:
    status: Optional[ProposalStatus] = None
    product_id: Optional[strawberry.ID] = None
    author_id: Optional[strawberry.ID] = None
    product_type: Optional[ProductType] = None
    direction: Optional[RateChangeDirection] = strawberry.field(default=None, description="Повышение или снижение")
    created_from: Optional[date] = None
    created_to: Optional[date] = None
    effective_from: Optional[date] = None
    effective_to: Optional[date] = None


@strawberry.input(name="ScenarioFilter")
class ScenarioFilterInput:
    scenario_type: Optional[ScenarioType] = None
    status: Optional[ScenarioStatus] = None
    proposal_id: Optional[strawberry.ID] = None


@strawberry.input(name="AlertFilter")
class AlertFilterInput:
    status: Optional[AlertStatus] = None
    severity: Optional[Severity] = None
    product_id: Optional[strawberry.ID] = None
    detected_from: Optional[date] = None
    detected_to: Optional[date] = None


@strawberry.input(name="ProductSort")
class ProductSortInput:
    field: ProductSortField
    direction: SortDirection = SortDirection.ASC


@strawberry.input(name="ProposalSort")
class ProposalSortInput:
    field: ProposalSortField
    direction: SortDirection = SortDirection.DESC


@strawberry.input(name="FactSort")
class FactSortInput:
    field: FactSortField
    direction: SortDirection = SortDirection.DESC


@strawberry.input(name="ScenarioSort")
class ScenarioSortInput:
    field: ScenarioSortField
    direction: SortDirection = SortDirection.DESC


@strawberry.input(name="AlertSort")
class AlertSortInput:
    field: AlertSortField
    direction: SortDirection = SortDirection.DESC


@strawberry.input(name="RateChangeInput")
class RateChangeInput:
    product_id: strawberry.ID
    new_rate: Decimal
    volume_change_pct: Optional[Decimal] = strawberry.field(
        default=Decimal("0"), description="Ожидаемое изменение объема портфеля, %")


@strawberry.input(name="ImpactPreviewInput")
class ImpactPreviewInput:
    base_period_id: strawberry.ID
    horizon_months: int
    changes: list[RateChangeInput]


@strawberry.input(name="RunForecastInput")
class RunForecastInput:
    name: str
    base_period_id: strawberry.ID
    horizon_months: int
    changes: list[RateChangeInput]
    proposal_id: Optional[strawberry.ID] = None


@strawberry.input(name="RunRetrospectiveInput")
class RunRetrospectiveInput:
    name: str
    product_id: strawberry.ID
    period_before_id: strawberry.ID
    period_after_id: strawberry.ID


@strawberry.input(name="RecordIndicatorValueInput")
class RecordIndicatorValueInput:
    indicator_code: str
    value_date: date = strawberry.field(name="date")
    value: Decimal


@strawberry.input(name="PeriodFactInput")
class PeriodFactInput:
    product_id: strawberry.ID
    avg_balance: Decimal
    interest_amount: Decimal
    avg_rate: Decimal
    new_volume: Decimal


@strawberry.input(name="LoadPeriodFactsInput")
class LoadPeriodFactsInput:
    period_label: str
    period_start: date
    period_end: date
    facts: list[PeriodFactInput]


@strawberry.input(name="CreateRateProposalInput")
class CreateRateProposalInput:
    product_id: strawberry.ID
    proposed_rate: Decimal
    effective_from: date
    justification: str


@strawberry.input(name="ReviseRateProposalInput")
class ReviseRateProposalInput:
    proposal_id: strawberry.ID
    proposed_rate: Optional[Decimal] = None
    effective_from: Optional[date] = None
    justification: Optional[str] = None


@strawberry.input(name="DecideRateProposalInput")
class DecideRateProposalInput:
    proposal_id: strawberry.ID
    decision: DecisionType
    comment: Optional[str] = None


@strawberry.input(name="CreateMonitoringRuleInput")
class CreateMonitoringRuleInput:
    name: str
    rule_type: RuleType
    comparison: Comparison
    threshold: Decimal
    severity: Severity
    product_id: Optional[strawberry.ID] = None


@strawberry.input(name="LoginInput")
class LoginInput:
    login: str
    password: str


@strawberry.input(name="RegisterUserInput")
class RegisterUserInput:
    login: str
    password: str
    full_name: str
    email: str
    role: UserRole
    department: Optional[str] = None
