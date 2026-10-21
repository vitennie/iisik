from enum import Enum


class StrEnum(str, Enum):
    def __str__(self) -> str:
        return self.value


class UserRole(StrEnum):
    ADMIN = "ADMIN"
    RATE_MANAGER = "RATE_MANAGER"
    ANALYST = "ANALYST"
    ALCO_MEMBER = "ALCO_MEMBER"
    RISK_MANAGER = "RISK_MANAGER"


class ProductKind(StrEnum):
    DEPOSIT = "DEPOSIT"
    LOAN = "LOAN"


class ClientSegment(StrEnum):
    RETAIL = "RETAIL"
    CORPORATE = "CORPORATE"


class ProposalStatus(StrEnum):
    DRAFT = "DRAFT"
    SUBMITTED = "SUBMITTED"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class DecisionType(StrEnum):
    APPROVE = "APPROVE"
    REJECT = "REJECT"


class PeriodStatus(StrEnum):
    OPEN = "OPEN"
    CLOSED = "CLOSED"


class ScenarioType(StrEnum):
    FORECAST = "FORECAST"
    RETROSPECTIVE = "RETROSPECTIVE"


class ScenarioStatus(StrEnum):
    CREATED = "CREATED"
    CALCULATED = "CALCULATED"
    OUTDATED = "OUTDATED"
    FAILED = "FAILED"


class ImpactMetric(StrEnum):
    INTEREST_INCOME = "INTEREST_INCOME"
    INTEREST_EXPENSE = "INTEREST_EXPENSE"
    NII = "NII"
    NIM = "NIM"
    AVG_BALANCE = "AVG_BALANCE"
    AVG_RATE = "AVG_RATE"
    RATE_EFFECT = "RATE_EFFECT"
    VOLUME_EFFECT = "VOLUME_EFFECT"


class RuleType(StrEnum):
    SPREAD_TO_BENCHMARK = "SPREAD_TO_BENCHMARK"
    MIN_NIM = "MIN_NIM"


class Comparison(StrEnum):
    LESS_THAN = "LESS_THAN"
    GREATER_THAN = "GREATER_THAN"


class Severity(StrEnum):
    INFO = "INFO"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"


class AlertStatus(StrEnum):
    OPEN = "OPEN"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    RESOLVED = "RESOLVED"


def check_values(enum_cls) -> str:
    return "(" + ", ".join(f"'{e.value}'" for e in enum_cls) + ")"


class SortDirection(StrEnum):
    ASC = "ASC"
    DESC = "DESC"


class ProductSortField(StrEnum):
    CODE = "CODE"
    NAME = "NAME"
    TERM = "TERM"
    CURRENT_RATE = "CURRENT_RATE"
    SPREAD = "SPREAD"


class ProposalSortField(StrEnum):
    CREATED_AT = "CREATED_AT"
    EFFECTIVE_FROM = "EFFECTIVE_FROM"
    RATE_CHANGE = "RATE_CHANGE"
    NII_DELTA = "NII_DELTA"


class FactSortField(StrEnum):
    AVG_BALANCE = "AVG_BALANCE"
    INTEREST_AMOUNT = "INTEREST_AMOUNT"
    AVG_RATE = "AVG_RATE"


class ScenarioSortField(StrEnum):
    CREATED_AT = "CREATED_AT"
    NII_DELTA = "NII_DELTA"


class AlertSortField(StrEnum):
    DETECTED_AT = "DETECTED_AT"
    SEVERITY = "SEVERITY"


class RateChangeDirection(StrEnum):
    INCREASE = "INCREASE"
    DECREASE = "DECREASE"
