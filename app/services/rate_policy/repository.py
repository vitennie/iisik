import uuid
from datetime import date
from typing import Optional, Sequence

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from app.services.rate_policy.models import Product, ProposalDecision, RateChangeProposal, RateVersion


class RatePolicyRepository:
    def __init__(self, session: Session):
        self.s = session

    def get_product(self, product_id: uuid.UUID) -> Optional[Product]:
        return self.s.get(Product, product_id)

    def list_products(self, product_type: Optional[str] = None, client_segment: Optional[str] = None,
                      currency: Optional[str] = None, active_only: bool = True,
                      ids: Optional[Sequence[uuid.UUID]] = None, search: Optional[str] = None,
                      order_by=None) -> list[Product]:
        q = select(Product).order_by(*(order_by or (Product.product_type, Product.code)))
        if search:
            pattern = f"%{search.strip()}%"
            q = q.where(or_(Product.code.ilike(pattern), Product.name.ilike(pattern)))
        if product_type:
            q = q.where(Product.product_type == product_type)
        if client_segment:
            q = q.where(Product.client_segment == client_segment)
        if currency:
            q = q.where(Product.currency == currency.upper())
        if active_only:
            q = q.where(Product.is_active.is_(True))
        if ids is not None:
            q = q.where(Product.id.in_(list(ids)))
        return list(self.s.scalars(q))

    def rates_on(self, product_ids: Sequence[uuid.UUID], on_date: date) -> list[RateVersion]:
        if not product_ids:
            return []
        q = (select(RateVersion)
             .where(RateVersion.product_id.in_(list(product_ids)),
                    RateVersion.effective_from <= on_date,
                    or_(RateVersion.effective_to.is_(None), RateVersion.effective_to >= on_date)))
        return list(self.s.scalars(q))

    def rate_history(self, product_id: uuid.UUID, date_from: Optional[date],
                     date_to: Optional[date]) -> list[RateVersion]:
        q = select(RateVersion).where(RateVersion.product_id == product_id)
        if date_to:
            q = q.where(RateVersion.effective_from <= date_to)
        if date_from:
            q = q.where(or_(RateVersion.effective_to.is_(None), RateVersion.effective_to >= date_from))
        return list(self.s.scalars(q.order_by(RateVersion.effective_from)))

    def get_proposal(self, proposal_id: uuid.UUID, *, for_update: bool = False) -> Optional[RateChangeProposal]:
        return self.s.get(RateChangeProposal, proposal_id, with_for_update=for_update)

    def list_proposals(self, status: Optional[str] = None, product_id: Optional[uuid.UUID] = None,
                       author_id: Optional[uuid.UUID] = None, product_type: Optional[str] = None,
                       direction: Optional[str] = None, created_from: Optional[date] = None,
                       created_to: Optional[date] = None, effective_from: Optional[date] = None,
                       effective_to: Optional[date] = None, visible_to: Optional[uuid.UUID] = None,
                       sort_field: str = "CREATED_AT", sort_desc: bool = True) -> list[RateChangeProposal]:
        P = RateChangeProposal
        q = self._filtered(select(P), status, product_id, author_id, product_type, direction,
                           created_from, created_to, effective_from, effective_to, visible_to)
        column = {
            "CREATED_AT": P.created_at,
            "EFFECTIVE_FROM": P.effective_from,
            "RATE_CHANGE": P.proposed_rate - P.current_rate,
            "NII_DELTA": P.impact_nii_delta,
        }[sort_field]
        order = column.desc() if sort_desc else column.asc()
        q = q.order_by(column.is_(None), order, P.created_at.desc())
        return list(self.s.scalars(q))

    def _filtered(self, q, status=None, product_id=None, author_id=None, product_type=None, direction=None,
                  created_from=None, created_to=None, effective_from=None, effective_to=None, visible_to=None):
        P = RateChangeProposal
        if visible_to is not None:
            q = q.where(or_(P.status != "DRAFT", P.author_id == visible_to))
        if status:
            q = q.where(P.status == status)
        if product_id:
            q = q.where(P.product_id == product_id)
        if author_id:
            q = q.where(P.author_id == author_id)
        if product_type:
            q = q.where(P.product_id.in_(select(Product.id).where(Product.product_type == product_type)))
        if direction == "INCREASE":
            q = q.where(P.proposed_rate > P.current_rate)
        elif direction == "DECREASE":
            q = q.where(P.proposed_rate < P.current_rate)
        if created_from:
            q = q.where(func.date(P.created_at) >= created_from)
        if created_to:
            q = q.where(func.date(P.created_at) <= created_to)
        if effective_from:
            q = q.where(P.effective_from >= effective_from)
        if effective_to:
            q = q.where(P.effective_from <= effective_to)
        return q

    def proposal_statistics(self, **flt):
        P = RateChangeProposal
        by_status = dict(self.s.execute(
            self._filtered(select(P.status, func.count(P.id)), **flt).group_by(P.status)).all())
        avg_change = self.s.scalar(self._filtered(
            select(func.avg(P.proposed_rate - P.current_rate)), **flt).where(P.status == "APPROVED"))
        nii = self.s.scalar(self._filtered(
            select(func.coalesce(func.sum(P.impact_nii_delta), 0)), **flt)
            .where(P.status.in_(["SUBMITTED", "APPROVED"])))
        return by_status, avg_change, nii

    def open_proposal_for_product(self, product_id: uuid.UUID,
                                  exclude_id: Optional[uuid.UUID] = None) -> Optional[RateChangeProposal]:
        q = select(RateChangeProposal).where(RateChangeProposal.product_id == product_id,
                                             RateChangeProposal.status.in_(["DRAFT", "SUBMITTED"]))
        if exclude_id:
            q = q.where(RateChangeProposal.id != exclude_id)
        return self.s.scalar(q.limit(1))

    def open_version(self, product_id: uuid.UUID) -> Optional[RateVersion]:
        q = (select(RateVersion).where(RateVersion.product_id == product_id, RateVersion.effective_to.is_(None))
             .order_by(RateVersion.effective_from.desc()).limit(1))
        return self.s.scalar(q)

    def versions_from(self, product_id: uuid.UUID, start: date) -> list[RateVersion]:
        q = select(RateVersion).where(RateVersion.product_id == product_id, RateVersion.effective_from >= start)
        return list(self.s.scalars(q))

    def list_decisions(self, proposal_id: uuid.UUID) -> list[ProposalDecision]:
        q = (select(ProposalDecision).where(ProposalDecision.proposal_id == proposal_id)
             .order_by(ProposalDecision.decided_at))
        return list(self.s.scalars(q))

    def add(self, obj) -> None:
        self.s.add(obj)
