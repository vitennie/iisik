from datetime import date, datetime, timezone
from decimal import Decimal

from app.services.market_data.models import IndicatorValue, MarketIndicator
from app.services.market_data.repository import MarketDataRepository, advance_cache_revision
from app.shared.db import ServiceDatabase
from app.shared.ids import stable_id

INDICATORS = [
    ("REFINANCING_RATE", "Ставка рефинансирования Национального банка", "BYN", "Национальный банк Республики Беларусь"),
    ("INTERBANK_ON_BYN", "Средневзвешенная ставка по однодневным межбанковским кредитам", "BYN", "Межбанковский рынок"),
    ("DEPOSIT_MARKET_BYN", "Средняя ставка по новым срочным депозитам физических лиц", "BYN", "Банковская статистика"),
    ("DEPOSIT_MARKET_USD", "Средняя ставка по новым срочным депозитам физических лиц", "USD", "Банковская статистика"),
]

MONTHLY = {
    "INTERBANK_ON_BYN": ["9.85", "9.70", "9.92", "9.60", "9.45", "9.38", "9.20", "9.15", "9.05", "8.98"],
    "DEPOSIT_MARKET_BYN": ["11.60", "11.55", "11.50", "11.40", "11.35", "11.20", "11.10", "11.00", "10.95", "10.90"],
    "DEPOSIT_MARKET_USD": ["2.10", "2.05", "2.05", "2.00", "1.95", "1.95", "1.90", "1.85", "1.85", "1.80"],
}
REFINANCING = [(date(2026, 1, 1), "9.50"), (date(2026, 6, 25), "9.25"), (date(2026, 9, 17), "9.00")]


def seed(db: ServiceDatabase) -> None:
    with db.session() as s:
        repo = MarketDataRepository(s)
        if repo.list_indicators():
            return
        loaded = datetime(2026, 10, 1, 8, 0, tzinfo=timezone.utc)
        advance_cache_revision(s, "catalog")
        for code, name, cur, source in INDICATORS:
            advance_cache_revision(s, code)
            ind = MarketIndicator(id=stable_id(f"indicator:{code}"), code=code, name=name, currency=cur,
                                  unit="% годовых", source=source)
            repo.add(ind)
            if code == "REFINANCING_RATE":
                points = REFINANCING
            else:
                points = [(date(2026, m + 1, 1), v) for m, v in enumerate(MONTHLY[code])]
            for d, v in points:
                repo.add(IndicatorValue(id=stable_id(f"ivalue:{code}:{d}"), indicator_id=ind.id,
                                        value_date=d, value=Decimal(v), loaded_at=loaded))
