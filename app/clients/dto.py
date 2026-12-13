from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from app.shared.enums import (
    AlertStatus, ClientSegment, Comparison, DecisionType, ImpactMetric,
    PeriodStatus, ProductKind, ProposalStatus, RateChangeDirection, RuleType, ScenarioStatus,
    ScenarioType, Severity, SortDirection, UserRole,
)


@dataclass(frozen=True)
class UserDTO:
    id: uuid.UUID
    full_name: str
    email: str
    role: UserRole
    department: Optional[str]
    is_active: bool
    login: Optional[str] = None


@dataclass(frozen=True)
class SessionDTO:
    session_id: str
    user_id: uuid.UUID
    created_at: datetime
    last_seen_at: datetime
    expires_in: int
    ip: str
    user_agent: str
    current: bool


@dataclass(frozen=True)
class AuthResultDTO:
    access_token: str
    token_type: str
    expires_at: datetime
    session_id: str
    session_ttl: int
    user: UserDTO


@dataclass(frozen=True)
class AuthenticatedDTO:
    user: UserDTO
    session: SessionDTO


@dataclass(frozen=True)
class MarketIndicatorDTO:
    id: uuid.UUID
    code: str
    name: str
    currency: str
    unit: str
    source: str


@dataclass(frozen=True)
class IndicatorValueDTO:
    indicator_code: str
    value_date: date
    value: Decimal


@dataclass(frozen=True)
class ProductDTO:
    id: uuid.UUID
    code: str
    name: str
    product_type: ProductKind
    client_segment: ClientSegment
    currency: str
    term_months: int
    benchmark_code: str
    is_active: bool


@dataclass(frozen=True)
class RateVersionDTO:
    id: uuid.UUID
    product_id: uuid.UUID
    rate: Decimal
    effective_from: date
    effective_to: Optional[date]
    proposal_id: Optional[uuid.UUID]


@dataclass(frozen=True)
class ProductRateDTO:
    product_id: uuid.UUID
    product_type: ProductKind
    benchmark_code: str
    rate: Decimal
    effective_from: date


@dataclass(frozen=True)
class ProductRateOverviewDTO:
    product: ProductDTO
    current_rate: Optional[Decimal]
    benchmark_value: Optional[Decimal]
    spread: Optional[Decimal]


@dataclass(frozen=True)
class ProposalDTO:
    id: uuid.UUID
    product_id: uuid.UUID
    author_id: uuid.UUID
    current_rate: Decimal
    proposed_rate: Decimal
    effective_from: date
    justification: str
    status: ProposalStatus
    benchmark_value: Optional[Decimal]
    impact_scenario_id: Optional[uuid.UUID]
    impact_nii_delta: Optional[Decimal]
    impact_nim_delta: Optional[Decimal]
    created_at: datetime
    submitted_at: Optional[datetime]
    decided_at: Optional[datetime]

    @property
    def rate_change(self) -> Decimal:
        return self.proposed_rate - self.current_rate


@dataclass(frozen=True)
class DecisionDTO:
    id: uuid.UUID
    proposal_id: uuid.UUID
    reviewer_id: uuid.UUID
    decision: DecisionType
    comment: Optional[str]
    decided_at: datetime


@dataclass(frozen=True)
class SortDTO:
    field: str
    direction: SortDirection = SortDirection.DESC


@dataclass(frozen=True)
class ProductFilterDTO:
    product_type: Optional[ProductKind] = None
    client_segment: Optional[ClientSegment] = None
    currency: Optional[str] = None
    active_only: bool = True
    search: Optional[str] = None


@dataclass(frozen=True)
class ProposalFilterDTO:
    status: Optional[ProposalStatus] = None
    product_id: Optional[uuid.UUID] = None
    author_id: Optional[uuid.UUID] = None
    product_type: Optional[ProductKind] = None
    direction: Optional[RateChangeDirection] = None
    created_from: Optional[date] = None
    created_to: Optional[date] = None
    effective_from: Optional[date] = None
    effective_to: Optional[date] = None


@dataclass(frozen=True)
class StatusCountDTO:
    status: str
    count: int


@dataclass(frozen=True)
class ProposalStatsDTO:
    total: int
    by_status: list[StatusCountDTO]
    approval_rate: Optional[Decimal]
    avg_approved_rate_change: Optional[Decimal]
    expected_nii_delta: Decimal


@dataclass(frozen=True)
class ReportingPeriodDTO:
    id: uuid.UUID
    label: str
    period_start: date
    period_end: date
    status: PeriodStatus


@dataclass(frozen=True)
class ProductPeriodFactDTO:
    id: uuid.UUID
    period_id: uuid.UUID
    product_id: uuid.UUID
    product_type: ProductKind
    avg_balance: Decimal
    interest_amount: Decimal
    avg_rate: Decimal
    new_volume: Decimal


@dataclass(frozen=True)
class BankPeriodMetricsDTO:
    period_id: uuid.UUID
    interest_income: Decimal
    interest_expense: Decimal
    net_interest_income: Decimal
    avg_earning_assets: Decimal
    avg_interest_bearing_liabilities: Decimal
    nim: Decimal
    spread: Decimal
    calculated_at: datetime


@dataclass(frozen=True)
class RateChangeDTO:
    product_id: uuid.UUID
    new_rate: Decimal
    volume_change_pct: Decimal = Decimal("0")


@dataclass(frozen=True)
class ScenarioRateChangeDTO:
    product_id: uuid.UUID
    product_type: ProductKind
    base_balance: Decimal
    current_rate: Decimal
    new_rate: Decimal
    volume_change_pct: Decimal


@dataclass(frozen=True)
class ScenarioResultDTO:
    product_id: Optional[uuid.UUID]
    metric: ImpactMetric
    base_value: Decimal
    projected_value: Decimal
    delta: Decimal
    delta_pct: Optional[Decimal]


@dataclass(frozen=True)
class ScenarioSummaryDTO:
    id: uuid.UUID
    scenario_type: ScenarioType
    status: ScenarioStatus
    proposal_id: Optional[uuid.UUID]
    nii_delta: Optional[Decimal]
    nim_delta: Optional[Decimal]


@dataclass(frozen=True)
class ScenarioDTO:
    id: uuid.UUID
    name: str
    scenario_type: ScenarioType
    status: ScenarioStatus
    base_period_id: uuid.UUID
    compare_period_id: Optional[uuid.UUID]
    horizon_months: int
    proposal_id: Optional[uuid.UUID]
    author_id: uuid.UUID
    created_at: datetime
    calculated_at: Optional[datetime]
    nii_delta: Optional[Decimal] = None
    nim_delta: Optional[Decimal] = None
    results: list[ScenarioResultDTO] = field(default_factory=list, compare=False)


@dataclass(frozen=True)
class ScenarioFilterDTO:
    scenario_type: Optional[ScenarioType] = None
    status: Optional[ScenarioStatus] = None
    proposal_id: Optional[uuid.UUID] = None


@dataclass(frozen=True)
class ImpactPreviewDTO:
    horizon_months: int
    results: list[ScenarioResultDTO] = field(default_factory=list)
    nii_delta: Decimal = Decimal("0")
    nim_delta: Decimal = Decimal("0")


@dataclass(frozen=True)
class RuleDTO:
    id: uuid.UUID
    name: str
    rule_type: RuleType
    product_id: Optional[uuid.UUID]
    comparison: Comparison
    threshold: Decimal
    severity: Severity
    is_active: bool
    created_by: uuid.UUID


@dataclass(frozen=True)
class RuleStatusDTO:
    rule_id: uuid.UUID
    current_value: Optional[Decimal]
    is_violated: bool


@dataclass(frozen=True)
class AlertDTO:
    id: uuid.UUID
    rule_id: uuid.UUID
    product_id: Optional[uuid.UUID]
    detected_value: Decimal
    threshold: Decimal
    severity: Severity
    message: str
    status: AlertStatus
    detected_at: datetime
    acknowledged_by: Optional[uuid.UUID]
    acknowledged_at: Optional[datetime]


@dataclass(frozen=True)
class AlertFilterDTO:
    status: Optional[AlertStatus] = None
    severity: Optional[Severity] = None
    product_id: Optional[uuid.UUID] = None
    detected_from: Optional[date] = None
    detected_to: Optional[date] = None


@dataclass(frozen=True)
class AlertStatsDTO:
    total: int
    by_status: list[StatusCountDTO]
    by_severity: list[StatusCountDTO]
    open_critical: int


@dataclass(frozen=True)
class NotificationDTO:
    id: uuid.UUID
    recipient_id: uuid.UUID
    alert_id: Optional[uuid.UUID]
    event_type: str
    title: str
    body: str
    is_read: bool
    created_at: datetime


@dataclass(frozen=True)
class PortfolioGroupDTO:
    product_type: ProductKind
    product_count: int
    total_balance: Decimal
    total_interest: Decimal
    weighted_avg_rate: Decimal
    balance_share_pct: Decimal


@dataclass(frozen=True)
class PortfolioSummaryDTO:
    period_id: uuid.UUID
    groups: list[PortfolioGroupDTO]
    total_balance: Decimal
    net_interest_income: Decimal


@dataclass(frozen=True)
class MetricsTrendPointDTO:
    period_id: uuid.UUID
    label: str
    net_interest_income: Decimal
    nim: Decimal
    spread: Decimal
    nii_change: Optional[Decimal]
    nii_change_pct: Optional[Decimal]
    nim_change: Optional[Decimal]


@dataclass(frozen=True)
class IndicatorStatsDTO:
    indicator_code: str
    count: int
    min_value: Optional[Decimal]
    max_value: Optional[Decimal]
    avg_value: Optional[Decimal]
    first_value: Optional[Decimal]
    last_value: Optional[Decimal]
    change: Optional[Decimal]
