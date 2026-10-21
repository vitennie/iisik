import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Numeric, SmallInteger, String, Uuid
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.shared.enums import ImpactMetric, ScenarioStatus, ScenarioType, check_values


class Base(DeclarativeBase):
    pass


class ImpactScenario(Base):
    __tablename__ = "impact_scenarios"
    __table_args__ = (
        CheckConstraint(f"scenario_type IN {check_values(ScenarioType)}", name="ck_scenarios_type"),
        CheckConstraint(f"status IN {check_values(ScenarioStatus)}", name="ck_scenarios_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(200))
    scenario_type: Mapped[str] = mapped_column(String(14))
    status: Mapped[str] = mapped_column(String(10))
    base_period_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    compare_period_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    horizon_months: Mapped[int] = mapped_column(SmallInteger)
    proposal_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    author_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    calculated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    rate_changes: Mapped[list["ScenarioRateChange"]] = relationship(back_populates="scenario")
    results: Mapped[list["ScenarioResult"]] = relationship(back_populates="scenario")


class ScenarioRateChange(Base):
    __tablename__ = "scenario_rate_changes"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    scenario_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("impact_scenarios.id"))
    product_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    product_type: Mapped[str] = mapped_column(String(10))
    base_balance: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    current_rate: Mapped[Decimal] = mapped_column(Numeric(6, 3))
    new_rate: Mapped[Decimal] = mapped_column(Numeric(6, 3))
    volume_change_pct: Mapped[Decimal] = mapped_column(Numeric(6, 2))

    scenario: Mapped[ImpactScenario] = relationship(back_populates="rate_changes")


class ScenarioResult(Base):
    __tablename__ = "scenario_results"
    __table_args__ = (CheckConstraint(f"metric IN {check_values(ImpactMetric)}", name="ck_results_metric"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    scenario_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("impact_scenarios.id"))
    product_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    metric: Mapped[str] = mapped_column(String(20))
    base_value: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    projected_value: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    delta: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    delta_pct: Mapped[Decimal | None] = mapped_column(Numeric(9, 4), nullable=True)

    scenario: Mapped[ImpactScenario] = relationship(back_populates="results")
