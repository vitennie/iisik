import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (Boolean, CheckConstraint, Date, DateTime, ForeignKey, Numeric, String, Text, Uuid)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.shared.enums import AlertStatus, Comparison, RuleType, Severity, check_values


class Base(DeclarativeBase):
    pass


class MonitoringRule(Base):
    __tablename__ = "monitoring_rules"
    __table_args__ = (
        CheckConstraint(f"rule_type IN {check_values(RuleType)}", name="ck_rules_type"),
        CheckConstraint(f"comparison IN {check_values(Comparison)}", name="ck_rules_comparison"),
        CheckConstraint(f"severity IN {check_values(Severity)}", name="ck_rules_severity"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(200))
    rule_type: Mapped[str] = mapped_column(String(30))
    product_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    comparison: Mapped[str] = mapped_column(String(12))
    threshold: Mapped[Decimal] = mapped_column(Numeric(9, 4))
    severity: Mapped[str] = mapped_column(String(8))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_value: Mapped[Decimal | None] = mapped_column(Numeric(9, 4), nullable=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[uuid.UUID] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    alerts: Mapped[list["Alert"]] = relationship(back_populates="rule")


class Alert(Base):
    __tablename__ = "alerts"
    __table_args__ = (CheckConstraint(f"status IN {check_values(AlertStatus)}", name="ck_alerts_status"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    rule_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("monitoring_rules.id"))
    product_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    detected_value: Mapped[Decimal] = mapped_column(Numeric(9, 4))
    threshold: Mapped[Decimal] = mapped_column(Numeric(9, 4))
    severity: Mapped[str] = mapped_column(String(8))
    message: Mapped[str] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(12))
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    acknowledged_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    rule: Mapped[MonitoringRule] = relationship(back_populates="alerts")


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    recipient_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    alert_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("alerts.id"), nullable=True)
    event_type: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class BenchmarkSnapshot(Base):
    __tablename__ = "benchmark_snapshots"

    indicator_code: Mapped[str] = mapped_column(String(40), primary_key=True)
    value: Mapped[Decimal] = mapped_column(Numeric(7, 4))
    value_date: Mapped[date] = mapped_column(Date)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
