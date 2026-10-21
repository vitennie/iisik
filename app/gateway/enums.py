import strawberry

from app.shared import enums as e

UserRole = strawberry.enum(e.UserRole, name="UserRole")
ProductType = strawberry.enum(e.ProductKind, name="ProductType")
ClientSegment = strawberry.enum(e.ClientSegment, name="ClientSegment")
ProposalStatus = strawberry.enum(e.ProposalStatus, name="ProposalStatus")
DecisionType = strawberry.enum(e.DecisionType, name="DecisionType")
PeriodStatus = strawberry.enum(e.PeriodStatus, name="PeriodStatus")
ScenarioType = strawberry.enum(e.ScenarioType, name="ScenarioType")
ScenarioStatus = strawberry.enum(e.ScenarioStatus, name="ScenarioStatus")
ImpactMetric = strawberry.enum(e.ImpactMetric, name="ImpactMetric")
RuleType = strawberry.enum(e.RuleType, name="RuleType")
Comparison = strawberry.enum(e.Comparison, name="Comparison")
Severity = strawberry.enum(e.Severity, name="Severity")
AlertStatus = strawberry.enum(e.AlertStatus, name="AlertStatus")

SortDirection = strawberry.enum(e.SortDirection, name="SortDirection")
ProductSortField = strawberry.enum(e.ProductSortField, name="ProductSortField")
ProposalSortField = strawberry.enum(e.ProposalSortField, name="ProposalSortField")
FactSortField = strawberry.enum(e.FactSortField, name="FactSortField")
ScenarioSortField = strawberry.enum(e.ScenarioSortField, name="ScenarioSortField")
AlertSortField = strawberry.enum(e.AlertSortField, name="AlertSortField")
RateChangeDirection = strawberry.enum(e.RateChangeDirection, name="RateChangeDirection")
