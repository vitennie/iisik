import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (CheckConstraint, Date, DateTime, ForeignKey, Numeric, String, UniqueConstraint,
                        Uuid)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.shared.enums import PeriodStatus, ProductKind, check_values


class Base(DeclarativeBase):
    pass


class ReportingPeriod(Base):
    __tablename__ = "reporting_periods"
    __table_args__ = (CheckConstraint(f"status IN {check_values(PeriodStatus)}", name="ck_periods_status"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    label: Mapped[str] = mapped_column(String(7), unique=True)
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(6))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    facts: Mapped[list["ProductPeriodFact"]] = relationship(back_populates="period")
    metrics: Mapped["BankPeriodMetrics | None"] = relationship(back_populates="period", uselist=False)


class ProductPeriodFact(Base):
    __tablename__ = "product_period_facts"
    __table_args__ = (
        UniqueConstraint("period_id", "product_id", name="uq_fact_period_product"),
        CheckConstraint(f"product_type IN {check_values(ProductKind)}", name="ck_facts_type"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    period_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("reporting_periods.id"))
    product_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    product_type: Mapped[str] = mapped_column(String(10))
    avg_balance: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    interest_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    avg_rate: Mapped[Decimal] = mapped_column(Numeric(6, 3))
    new_volume: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    loaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    period: Mapped[ReportingPeriod] = relationship(back_populates="facts")


class BankPeriodMetrics(Base):
    __tablename__ = "bank_period_metrics"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    period_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("reporting_periods.id"), unique=True)
    interest_income: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    interest_expense: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    net_interest_income: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    avg_earning_assets: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    avg_interest_bearing_liabilities: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    nim: Mapped[Decimal] = mapped_column(Numeric(7, 4))
    spread: Mapped[Decimal] = mapped_column(Numeric(7, 4))
    calculated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    period: Mapped[ReportingPeriod] = relationship(back_populates="metrics")
