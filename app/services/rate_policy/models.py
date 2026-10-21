import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (Boolean, CheckConstraint, Date, DateTime, ForeignKey, Numeric, SmallInteger,
                        String, Text, Uuid)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.shared.enums import ClientSegment, DecisionType, ProductKind, ProposalStatus, check_values


class Base(DeclarativeBase):
    pass


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (
        CheckConstraint(f"product_type IN {check_values(ProductKind)}", name="ck_products_type"),
        CheckConstraint(f"client_segment IN {check_values(ClientSegment)}", name="ck_products_segment"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    product_type: Mapped[str] = mapped_column(String(10))
    client_segment: Mapped[str] = mapped_column(String(10))
    currency: Mapped[str] = mapped_column(String(3))
    term_months: Mapped[int] = mapped_column(SmallInteger)
    benchmark_code: Mapped[str] = mapped_column(String(40))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    rate_versions: Mapped[list["RateVersion"]] = relationship(back_populates="product")


class RateChangeProposal(Base):
    __tablename__ = "rate_change_proposals"
    __table_args__ = (CheckConstraint(f"status IN {check_values(ProposalStatus)}", name="ck_proposals_status"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    product_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("products.id"))
    author_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    current_rate: Mapped[Decimal] = mapped_column(Numeric(6, 3))
    proposed_rate: Mapped[Decimal] = mapped_column(Numeric(6, 3))
    effective_from: Mapped[date] = mapped_column(Date)
    justification: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(10))
    benchmark_value: Mapped[Decimal | None] = mapped_column(Numeric(7, 4), nullable=True)
    impact_scenario_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    impact_nii_delta: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    impact_nim_delta: Mapped[Decimal | None] = mapped_column(Numeric(7, 4), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    decisions: Mapped[list["ProposalDecision"]] = relationship(back_populates="proposal")


class RateVersion(Base):
    __tablename__ = "rate_versions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    product_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("products.id"))
    rate: Mapped[Decimal] = mapped_column(Numeric(6, 3))
    effective_from: Mapped[date] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    proposal_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("rate_change_proposals.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    product: Mapped[Product] = relationship(back_populates="rate_versions")


class ProposalDecision(Base):
    __tablename__ = "proposal_decisions"
    __table_args__ = (CheckConstraint(f"decision IN {check_values(DecisionType)}", name="ck_decisions_decision"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    proposal_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rate_change_proposals.id"))
    reviewer_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    decision: Mapped[str] = mapped_column(String(8))
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    proposal: Mapped[RateChangeProposal] = relationship(back_populates="decisions")
