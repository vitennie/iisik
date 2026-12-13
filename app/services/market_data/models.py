import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Date, DateTime, ForeignKey, Numeric, String, UniqueConstraint, Uuid
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class MarketIndicator(Base):
    __tablename__ = "market_indicators"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    currency: Mapped[str] = mapped_column(String(3))
    unit: Mapped[str] = mapped_column(String(20))
    source: Mapped[str] = mapped_column(String(100))

    values: Mapped[list["IndicatorValue"]] = relationship(back_populates="indicator")


class CacheRevision(Base):
    __tablename__ = "market_cache_revisions"

    scope: Mapped[str] = mapped_column(String(40), primary_key=True)
    version: Mapped[uuid.UUID] = mapped_column(Uuid)


class IndicatorValue(Base):
    __tablename__ = "indicator_values"
    __table_args__ = (UniqueConstraint("indicator_id", "value_date", name="uq_indicator_value_date"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    indicator_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("market_indicators.id"))
    value_date: Mapped[date] = mapped_column(Date)
    value: Mapped[Decimal] = mapped_column(Numeric(7, 4))
    loaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    indicator: Mapped[MarketIndicator] = relationship(back_populates="values")
