from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Optional

from app.clients.dto import IndicatorStatsDTO, IndicatorValueDTO, MarketIndicatorDTO
from app.clients.events import EventPublisher, publish_on_commit
from app.services.market_data.models import IndicatorValue, MarketIndicator
from app.services.market_data.repository import MarketDataRepository, advance_cache_revision
from app.shared.db import ServiceDatabase
from app.shared.enums import UserRole
from app.shared.errors import NotFoundError, PreconditionError, ValidationError
from app.shared.security import Actor, require_role

VALUE_Q = Decimal("0.0001")
MIN_VALUE, MAX_VALUE = Decimal("-10"), Decimal("100")


def indicator_dto(i: MarketIndicator) -> MarketIndicatorDTO:
    return MarketIndicatorDTO(id=i.id, code=i.code, name=i.name, currency=i.currency,
                              unit=i.unit, source=i.source)


def value_dto(code: str, v: IndicatorValue) -> IndicatorValueDTO:
    return IndicatorValueDTO(indicator_code=code, value_date=v.value_date, value=v.value)


def _check_interval(date_from: date, date_to: date) -> None:
    if date_from > date_to:
        raise ValidationError("Дата начала интервала позже даты окончания",
                              date_from=str(date_from), date_to=str(date_to))


class MarketDataService:
    def __init__(self, db: ServiceDatabase, events: EventPublisher):
        self.db = db
        self.events = events

    def _indicator(self, repo: MarketDataRepository, code: str, *, for_update: bool = False) -> MarketIndicator:
        ind = repo.get_indicator_by_code(code, for_update=for_update)
        if ind is None:
            raise NotFoundError("Рыночный индикатор", code)
        return ind

    def list_indicators(self) -> list[MarketIndicatorDTO]:
        with self.db.session() as s:
            return [indicator_dto(i) for i in MarketDataRepository(s).list_indicators()]

    def get_indicator(self, code: str) -> MarketIndicatorDTO:
        with self.db.session() as s:
            return indicator_dto(self._indicator(MarketDataRepository(s), code))

    def get_latest_value(self, code: str, on_date: date) -> Optional[IndicatorValueDTO]:
        with self.db.session() as s:
            repo = MarketDataRepository(s)
            ind = self._indicator(repo, code)
            v = repo.latest_value(ind.id, on_date)
            return value_dto(code, v) if v else None

    def list_values(self, code: str, date_from: date, date_to: date) -> list[IndicatorValueDTO]:
        _check_interval(date_from, date_to)
        with self.db.session() as s:
            repo = MarketDataRepository(s)
            ind = self._indicator(repo, code)
            return [value_dto(code, v) for v in repo.values_between(ind.id, date_from, date_to)]

    def get_statistics(self, code: str, date_from: date, date_to: date) -> IndicatorStatsDTO:
        _check_interval(date_from, date_to)
        with self.db.session() as s:
            repo = MarketDataRepository(s)
            ind = self._indicator(repo, code)
            count, vmin, vmax, vavg = repo.statistics(ind.id, date_from, date_to)
            values = repo.values_between(ind.id, date_from, date_to)
            first = values[0].value if values else None
            last = values[-1].value if values else None
            return IndicatorStatsDTO(
                indicator_code=code, count=count, min_value=vmin, max_value=vmax,
                avg_value=Decimal(str(vavg)).quantize(VALUE_Q) if vavg is not None else None,
                first_value=first, last_value=last,
                change=(last - first).quantize(VALUE_Q) if values else None)

    def record_value(self, actor: Actor, code: str, value_date: date, value: Decimal) -> IndicatorValueDTO:
        require_role(actor, UserRole.ANALYST, UserRole.ADMIN, action="загрузку значений индикаторов")
        if not MIN_VALUE <= value <= MAX_VALUE:
            raise ValidationError(f"Значение должно быть в диапазоне от {MIN_VALUE} до {MAX_VALUE} % годовых",
                                  field="value")
        if value_date > date.today():
            raise ValidationError("Нельзя загрузить значение на будущую дату", field="date")
        with self.db.session() as s:
            repo = MarketDataRepository(s)
            ind = self._indicator(repo, code, for_update=True)
            if repo.value_on(ind.id, value_date) is not None:
                raise PreconditionError(f"Значение индикатора {code} на {value_date} уже загружено")
            previous = repo.latest_value(ind.id, value_date)
            row = IndicatorValue(indicator_id=ind.id, value_date=value_date, value=value.quantize(VALUE_Q),
                                 loaded_at=datetime.now(timezone.utc))
            repo.add(row)
            s.flush()
            result = value_dto(code, row)
            prev_value = previous.value if previous else None
            advance_cache_revision(s, code)
            publish_on_commit(self.events, s, "IndicatorValueRecorded", code, "market-data-service",
                              {"indicator_code": code, "value_date": value_date, "value": result.value,
                               "previous_value": prev_value})
        return result
