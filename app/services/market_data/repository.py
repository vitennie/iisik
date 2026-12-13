import uuid
from datetime import date
from typing import Optional

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.services.market_data.models import CacheRevision, IndicatorValue, MarketIndicator


class MarketDataRepository:
    def __init__(self, session: Session):
        self.s = session

    def list_indicators(self) -> list[MarketIndicator]:
        return list(self.s.scalars(select(MarketIndicator).order_by(MarketIndicator.code)))

    def get_indicator_by_code(self, code: str, *, for_update: bool = False) -> Optional[MarketIndicator]:
        query = select(MarketIndicator).where(MarketIndicator.code == code)
        return self.s.scalar(query.with_for_update() if for_update else query)

    def latest_value(self, indicator_id, on_date: date) -> Optional[IndicatorValue]:
        q = (select(IndicatorValue)
             .where(IndicatorValue.indicator_id == indicator_id, IndicatorValue.value_date <= on_date)
             .order_by(IndicatorValue.value_date.desc())
             .limit(1))
        return self.s.scalar(q)

    def values_between(self, indicator_id, date_from: date, date_to: date) -> list[IndicatorValue]:
        q = (select(IndicatorValue)
             .where(IndicatorValue.indicator_id == indicator_id,
                    IndicatorValue.value_date >= date_from,
                    IndicatorValue.value_date <= date_to)
             .order_by(IndicatorValue.value_date))
        return list(self.s.scalars(q))

    def add(self, obj) -> None:
        self.s.add(obj)

    def value_on(self, indicator_id, value_date: date) -> Optional[IndicatorValue]:
        return self.s.scalar(select(IndicatorValue).where(IndicatorValue.indicator_id == indicator_id,
                                                          IndicatorValue.value_date == value_date))

    def statistics(self, indicator_id, date_from: date, date_to: date):
        from sqlalchemy import func
        q = (select(func.count(IndicatorValue.id), func.min(IndicatorValue.value),
                    func.max(IndicatorValue.value), func.avg(IndicatorValue.value))
             .where(IndicatorValue.indicator_id == indicator_id,
                    IndicatorValue.value_date >= date_from, IndicatorValue.value_date <= date_to))
        return self.s.execute(q).one()


def advance_cache_revision(session: Session, scope: str) -> None:
    insert = postgres_insert if session.bind.dialect.name == "postgresql" else sqlite_insert
    version = uuid.uuid4()
    stmt = insert(CacheRevision).values(scope=scope, version=version)
    session.execute(stmt.on_conflict_do_update(index_elements=[CacheRevision.scope],
                                               set_={"version": version}))
