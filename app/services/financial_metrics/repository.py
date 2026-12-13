import uuid
from typing import Optional, Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.services.financial_metrics.models import BankPeriodMetrics, ProductPeriodFact, ReportingPeriod


class FinanceRepository:
    def __init__(self, session: Session):
        self.s = session

    def list_periods(self) -> list[ReportingPeriod]:
        return list(self.s.scalars(select(ReportingPeriod).order_by(ReportingPeriod.period_start.desc())))

    def get_period(self, period_id: uuid.UUID, *, for_update: bool = False) -> Optional[ReportingPeriod]:
        return self.s.get(ReportingPeriod, period_id, with_for_update=for_update)

    def get_period_by_label(self, label: str, *, for_update: bool = False) -> Optional[ReportingPeriod]:
        query = select(ReportingPeriod).where(ReportingPeriod.label == label)
        return self.s.scalar(query.with_for_update() if for_update else query)

    def latest_closed(self) -> Optional[ReportingPeriod]:
        q = (select(ReportingPeriod).where(ReportingPeriod.status == "CLOSED")
             .order_by(ReportingPeriod.period_start.desc()).limit(1))
        return self.s.scalar(q)

    def facts(self, period_id: uuid.UUID, product_ids: Optional[Sequence[uuid.UUID]] = None,
              product_type: Optional[str] = None, sort_field: Optional[str] = None,
              sort_desc: bool = True) -> list[ProductPeriodFact]:
        F = ProductPeriodFact
        q = select(F).where(F.period_id == period_id)
        if product_ids is not None:
            q = q.where(F.product_id.in_(list(product_ids)))
        if product_type:
            q = q.where(F.product_type == product_type)
        if sort_field:
            column = {"AVG_BALANCE": F.avg_balance, "INTEREST_AMOUNT": F.interest_amount,
                      "AVG_RATE": F.avg_rate}[sort_field]
            return list(self.s.scalars(q.order_by(column.desc() if sort_desc else column.asc())))
        return list(self.s.scalars(q.order_by(F.product_type, F.avg_balance.desc())))

    def portfolio_groups(self, period_id: uuid.UUID):
        F = ProductPeriodFact
        q = (select(F.product_type, func.count(F.id), func.sum(F.avg_balance), func.sum(F.interest_amount),
                    func.sum(F.avg_balance * F.avg_rate))
             .where(F.period_id == period_id).group_by(F.product_type).order_by(F.product_type))
        return self.s.execute(q).all()

    def closed_periods_with_metrics(self):
        q = (select(ReportingPeriod, BankPeriodMetrics)
             .join(BankPeriodMetrics, BankPeriodMetrics.period_id == ReportingPeriod.id)
             .order_by(ReportingPeriod.period_start))
        return self.s.execute(q).all()

    def fact(self, period_id: uuid.UUID, product_id: uuid.UUID) -> Optional[ProductPeriodFact]:
        q = select(ProductPeriodFact).where(ProductPeriodFact.period_id == period_id,
                                            ProductPeriodFact.product_id == product_id)
        return self.s.scalar(q)

    def metrics(self, period_id: uuid.UUID) -> Optional[BankPeriodMetrics]:
        return self.s.scalar(select(BankPeriodMetrics).where(BankPeriodMetrics.period_id == period_id))

    def add(self, obj) -> None:
        self.s.add(obj)
