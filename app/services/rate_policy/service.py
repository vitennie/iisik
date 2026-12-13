import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional, Sequence

from app.clients.dto import (DecisionDTO, ProductDTO, ProductFilterDTO, ProductRateDTO,
                             ProductRateOverviewDTO, ProposalDTO, ProposalFilterDTO, ProposalStatsDTO,
                             RateVersionDTO, SortDTO, StatusCountDTO)
from app.clients.events import EventPublisher, publish_on_commit
from app.clients.interfaces import ImpactAnalysisClient, MarketDataClient
from app.services.rate_policy.models import Product, ProposalDecision, RateChangeProposal, RateVersion
from app.services.rate_policy.repository import RatePolicyRepository
from app.shared.db import ServiceDatabase
from app.shared.enums import (ClientSegment, DecisionType, ProductKind, ProductSortField, ProposalStatus,
                              ScenarioStatus, SortDirection, UserRole)
from app.shared.errors import (ForbiddenError, NotFoundError, PreconditionError, ServiceUnavailableError,
                               ValidationError)
from app.shared.security import Actor, require_role

RATE_Q = Decimal("0.001")
SPREAD_Q = Decimal("0.0001")
MAX_RATE_STEP = Decimal("3.000")
MAX_HORIZON_DAYS = 365
MIN_JUSTIFICATION = 20
PRODUCER = "rate-policy-service"


def product_dto(p: Product) -> ProductDTO:
    return ProductDTO(id=p.id, code=p.code, name=p.name, product_type=ProductKind(p.product_type),
                      client_segment=ClientSegment(p.client_segment), currency=p.currency,
                      term_months=p.term_months, benchmark_code=p.benchmark_code, is_active=p.is_active)


def rate_dto(v: RateVersion) -> RateVersionDTO:
    return RateVersionDTO(id=v.id, product_id=v.product_id, rate=v.rate, effective_from=v.effective_from,
                          effective_to=v.effective_to, proposal_id=v.proposal_id)


def proposal_dto(p: RateChangeProposal) -> ProposalDTO:
    return ProposalDTO(
        id=p.id, product_id=p.product_id, author_id=p.author_id, current_rate=p.current_rate,
        proposed_rate=p.proposed_rate, effective_from=p.effective_from, justification=p.justification,
        status=ProposalStatus(p.status), benchmark_value=p.benchmark_value,
        impact_scenario_id=p.impact_scenario_id, impact_nii_delta=p.impact_nii_delta,
        impact_nim_delta=p.impact_nim_delta, created_at=p.created_at, submitted_at=p.submitted_at,
        decided_at=p.decided_at)


def decision_dto(d: ProposalDecision) -> DecisionDTO:
    return DecisionDTO(id=d.id, proposal_id=d.proposal_id, reviewer_id=d.reviewer_id,
                       decision=DecisionType(d.decision), comment=d.comment, decided_at=d.decided_at)


def calc_spread(rate: Optional[Decimal], benchmark: Optional[Decimal]) -> Optional[Decimal]:
    if rate is None or benchmark is None:
        return None
    return (rate - benchmark).quantize(SPREAD_Q)


def _sort_key_none_last(value, desc: bool):
    if value is None:
        return (1, 0)
    return (0, -value if desc else value)


class RatePolicyService:
    def __init__(self, db: ServiceDatabase, market: MarketDataClient, analysis: ImpactAnalysisClient,
                 events: EventPublisher):
        self.db = db
        self.market = market
        self.analysis = analysis
        self.events = events

    def list_products(self, flt: ProductFilterDTO = ProductFilterDTO(), sort: Optional[SortDTO] = None,
                      on_date: Optional[date] = None,
                      ids: Optional[Sequence[uuid.UUID]] = None) -> list[ProductDTO]:
        field = ProductSortField(sort.field) if sort else None
        desc = bool(sort and sort.direction == SortDirection.DESC)
        order_by = None
        if field in (ProductSortField.CODE, ProductSortField.NAME, ProductSortField.TERM):
            column = {ProductSortField.CODE: Product.code, ProductSortField.NAME: Product.name,
                      ProductSortField.TERM: Product.term_months}[field]
            order_by = (column.desc() if desc else column.asc(), Product.code)
        with self.db.session() as s:
            items = [product_dto(p) for p in RatePolicyRepository(s).list_products(
                product_type=flt.product_type.value if flt.product_type else None,
                client_segment=flt.client_segment.value if flt.client_segment else None,
                currency=flt.currency, active_only=flt.active_only, search=flt.search, order_by=order_by, ids=ids)]
        if field in (ProductSortField.CURRENT_RATE, ProductSortField.SPREAD):
            overview = {o.product.id: o for o in self._overview(items, on_date or date.today())}
            attr = "current_rate" if field == ProductSortField.CURRENT_RATE else "spread"
            items.sort(key=lambda p: _sort_key_none_last(getattr(overview[p.id], attr), desc))
        return items

    def get_product(self, product_id: uuid.UUID) -> ProductDTO:
        with self.db.session() as s:
            p = RatePolicyRepository(s).get_product(product_id)
            if p is None:
                raise NotFoundError("Продукт", product_id)
            return product_dto(p)

    def get_products_by_ids(self, ids: Sequence[uuid.UUID]) -> list[ProductDTO]:
        with self.db.session() as s:
            return [product_dto(p) for p in RatePolicyRepository(s).list_products(active_only=False, ids=ids)]

    def get_current_rates(self, product_ids: Sequence[uuid.UUID], on_date: date) -> list[ProductRateDTO]:
        with self.db.session() as s:
            repo = RatePolicyRepository(s)
            products = {p.id: p for p in repo.list_products(active_only=False, ids=product_ids)}
            missing = set(product_ids) - set(products)
            if missing:
                raise NotFoundError("Продукт", ", ".join(sorted(str(m) for m in missing)))
            return [ProductRateDTO(product_id=v.product_id,
                                   product_type=ProductKind(products[v.product_id].product_type),
                                   benchmark_code=products[v.product_id].benchmark_code,
                                   rate=v.rate, effective_from=v.effective_from)
                    for v in repo.rates_on(product_ids, on_date)]

    def get_current_rate(self, product_id: uuid.UUID, on_date: date) -> Optional[RateVersionDTO]:
        self.get_product(product_id)
        with self.db.session() as s:
            versions = RatePolicyRepository(s).rates_on([product_id], on_date)
            return rate_dto(versions[0]) if versions else None

    def get_rate_history(self, product_id: uuid.UUID, date_from: Optional[date] = None,
                         date_to: Optional[date] = None) -> list[RateVersionDTO]:
        if date_from and date_to and date_from > date_to:
            raise ValidationError("Дата начала интервала позже даты окончания")
        self.get_product(product_id)
        with self.db.session() as s:
            return [rate_dto(v) for v in RatePolicyRepository(s).rate_history(product_id, date_from, date_to)]

    def _benchmark_value(self, code: str, on_date: date) -> Optional[Decimal]:
        try:
            v = self.market.get_latest_value(code, on_date)
        except (ServiceUnavailableError, NotFoundError):
            return None
        return v.value if v else None

    def get_spread_to_benchmark(self, product_id: uuid.UUID, on_date: date) -> Optional[Decimal]:
        product = self.get_product(product_id)
        rate = self.get_current_rate(product_id, on_date)
        bench = self._benchmark_value(product.benchmark_code, on_date)
        return calc_spread(rate.rate if rate else None, bench)

    def _overview(self, products: list[ProductDTO], on_date: date) -> list[ProductRateOverviewDTO]:
        with self.db.session() as s:
            rates = {v.product_id: v.rate
                     for v in RatePolicyRepository(s).rates_on([p.id for p in products], on_date)}
        bench_cache: dict[str, Optional[Decimal]] = {}
        result = []
        for p in products:
            if p.benchmark_code not in bench_cache:
                bench_cache[p.benchmark_code] = self._benchmark_value(p.benchmark_code, on_date)
            bench = bench_cache[p.benchmark_code]
            rate = rates.get(p.id)
            result.append(ProductRateOverviewDTO(product=p, current_rate=rate, benchmark_value=bench,
                                                 spread=calc_spread(rate, bench)))
        return result

    def get_rate_overview(self, on_date: date) -> list[ProductRateOverviewDTO]:
        return self._overview(self.list_products(ProductFilterDTO(active_only=True)), on_date)

    @staticmethod
    def _flt_kwargs(flt: ProposalFilterDTO) -> dict:
        return dict(status=flt.status.value if flt.status else None, product_id=flt.product_id,
                    author_id=flt.author_id, product_type=flt.product_type.value if flt.product_type else None,
                    direction=flt.direction.value if flt.direction else None,
                    created_from=flt.created_from, created_to=flt.created_to,
                    effective_from=flt.effective_from, effective_to=flt.effective_to)

    @staticmethod
    def _visible_to(viewer: Optional[Actor]) -> Optional[uuid.UUID]:
        if viewer is None or viewer.is_admin:
            return None
        return viewer.user_id

    def list_proposals(self, flt: ProposalFilterDTO = ProposalFilterDTO(), sort: Optional[SortDTO] = None,
                       viewer: Optional[Actor] = None) -> list[ProposalDTO]:
        sort = sort or SortDTO(field="CREATED_AT", direction=SortDirection.DESC)
        with self.db.session() as s:
            items = RatePolicyRepository(s).list_proposals(
                **self._flt_kwargs(flt), visible_to=self._visible_to(viewer),
                sort_field=sort.field, sort_desc=sort.direction == SortDirection.DESC)
            return [proposal_dto(p) for p in items]

    def proposal_statistics(self, flt: ProposalFilterDTO = ProposalFilterDTO(),
                            viewer: Optional[Actor] = None) -> ProposalStatsDTO:
        kwargs = self._flt_kwargs(flt)
        kwargs["visible_to"] = self._visible_to(viewer)
        kwargs.pop("status")
        with self.db.session() as s:
            by_status, avg_change, nii = RatePolicyRepository(s).proposal_statistics(**kwargs)
        counts = [StatusCountDTO(status=st.value, count=int(by_status.get(st.value, 0))) for st in ProposalStatus]
        approved = by_status.get("APPROVED", 0)
        decided = approved + by_status.get("REJECTED", 0)
        return ProposalStatsDTO(
            total=sum(c.count for c in counts), by_status=counts,
            approval_rate=(Decimal(approved) * 100 / decided).quantize(Decimal("0.1")) if decided else None,
            avg_approved_rate_change=Decimal(str(avg_change)).quantize(RATE_Q) if avg_change is not None else None,
            expected_nii_delta=Decimal(str(nii)).quantize(Decimal("0.01")))

    def get_proposal(self, proposal_id: uuid.UUID, viewer: Optional[Actor] = None) -> ProposalDTO:
        with self.db.session() as s:
            p = self._proposal(RatePolicyRepository(s), proposal_id)
            visible_to = self._visible_to(viewer)
            if visible_to is not None and p.status == ProposalStatus.DRAFT.value and p.author_id != visible_to:
                raise NotFoundError("Предложение об изменении ставки", proposal_id)
            return proposal_dto(p)

    def list_decisions(self, proposal_id: uuid.UUID) -> list[DecisionDTO]:
        with self.db.session() as s:
            return [decision_dto(d) for d in RatePolicyRepository(s).list_decisions(proposal_id)]

    @staticmethod
    def _proposal(repo: RatePolicyRepository, proposal_id: uuid.UUID, *, for_update: bool = False) -> RateChangeProposal:
        p = repo.get_proposal(proposal_id, for_update=for_update)
        if p is None:
            raise NotFoundError("Предложение об изменении ставки", proposal_id)
        return p

    def _validate_terms(self, repo: RatePolicyRepository, product: Product, proposed_rate: Decimal,
                        effective_from: date, justification: str) -> Decimal:
        today = date.today()
        if not product.is_active:
            raise PreconditionError(f"Продукт {product.code} выведен из продажи, изменение ставки невозможно")
        if not Decimal("0") < proposed_rate <= Decimal("100"):
            raise ValidationError("Ставка должна быть больше 0 и не больше 100 % годовых", field="proposedRate")
        if effective_from <= today:
            raise ValidationError("Дата вступления в силу должна быть позже текущей даты", field="effectiveFrom")
        if effective_from > today + timedelta(days=MAX_HORIZON_DAYS):
            raise ValidationError("Дата вступления в силу не может быть позже чем через год",
                                  field="effectiveFrom")
        if len((justification or "").strip()) < MIN_JUSTIFICATION:
            raise ValidationError(f"Обоснование должно содержать не менее {MIN_JUSTIFICATION} символов",
                                  field="justification")
        current = repo.rates_on([product.id], today)
        if not current:
            raise PreconditionError(f"У продукта {product.code} нет действующей ставки")
        current_rate = current[0].rate
        if proposed_rate.quantize(RATE_Q) == current_rate:
            raise ValidationError("Предлагаемая ставка совпадает с действующей", field="proposedRate")
        if abs(proposed_rate - current_rate) > MAX_RATE_STEP:
            raise ValidationError(f"Изменение ставки за одно решение не может превышать {MAX_RATE_STEP} п. п.",
                                  field="proposedRate")
        return current_rate

    def create_proposal(self, actor: Actor, product_id: uuid.UUID, proposed_rate: Decimal,
                        effective_from: date, justification: str) -> ProposalDTO:
        require_role(actor, UserRole.RATE_MANAGER, action="подготовку предложений об изменении ставок")
        with self.db.session() as s:
            repo = RatePolicyRepository(s)
            product = repo.get_product(product_id)
            if product is None:
                raise NotFoundError("Продукт", product_id)
            current_rate = self._validate_terms(repo, product, proposed_rate, effective_from, justification)
            if repo.open_proposal_for_product(product_id):
                raise PreconditionError(f"По продукту {product.code} уже есть предложение в работе "
                                        f"(черновик или на рассмотрении)")
            benchmark_code = product.benchmark_code
        benchmark = self._benchmark_value(benchmark_code, date.today())
        with self.db.session() as s:
            p = RateChangeProposal(product_id=product_id, author_id=actor.user_id, current_rate=current_rate,
                                   proposed_rate=proposed_rate.quantize(RATE_Q), effective_from=effective_from,
                                   justification=justification.strip(), status=ProposalStatus.DRAFT.value,
                                   benchmark_value=benchmark, created_at=datetime.now(timezone.utc))
            RatePolicyRepository(s).add(p)
            s.flush()
            return proposal_dto(p)

    def revise_proposal(self, actor: Actor, proposal_id: uuid.UUID, proposed_rate: Optional[Decimal] = None,
                        effective_from: Optional[date] = None, justification: Optional[str] = None) -> ProposalDTO:
        with self.db.session() as s:
            repo = RatePolicyRepository(s)
            p = self._proposal(repo, proposal_id, for_update=True)
            if p.author_id != actor.user_id and not actor.is_system:
                raise ForbiddenError("Изменять предложение может только его автор")
            if p.status not in (ProposalStatus.DRAFT.value, ProposalStatus.REJECTED.value):
                raise PreconditionError(f"Изменить можно только черновик или отклоненное предложение "
                                        f"(текущий статус {p.status})")
            new_rate = proposed_rate if proposed_rate is not None else p.proposed_rate
            new_date = effective_from or p.effective_from
            new_text = justification if justification is not None else p.justification
            product = repo.get_product(p.product_id)
            if repo.open_proposal_for_product(p.product_id, exclude_id=p.id):
                raise PreconditionError("По продукту уже есть другое предложение в работе")
            p.current_rate = self._validate_terms(repo, product, new_rate, new_date, new_text)
            terms_changed = new_rate.quantize(RATE_Q) != p.proposed_rate or new_date != p.effective_from
            p.proposed_rate, p.effective_from, p.justification = new_rate.quantize(RATE_Q), new_date, new_text.strip()
            if terms_changed or p.status == ProposalStatus.REJECTED.value:
                p.impact_scenario_id = p.impact_nii_delta = p.impact_nim_delta = None
            p.status, p.submitted_at, p.decided_at = ProposalStatus.DRAFT.value, None, None
            s.flush()
            return proposal_dto(p)

    def submit_proposal(self, actor: Actor, proposal_id: uuid.UUID) -> ProposalDTO:
        require_role(actor, UserRole.RATE_MANAGER, action="направление предложений на КУАП")
        with self.db.session() as s:
            p = self._proposal(RatePolicyRepository(s), proposal_id)
            if p.author_id != actor.user_id:
                raise ForbiddenError("Направить предложение на рассмотрение может только его автор")
            if p.status != ProposalStatus.DRAFT.value:
                raise PreconditionError(f"На рассмотрение направляется только черновик (текущий статус {p.status})")
            if p.effective_from <= date.today():
                raise PreconditionError("Дата вступления в силу уже наступила, измените предложение")
            if p.impact_scenario_id is None:
                raise PreconditionError("К предложению не прикреплен анализ влияния: выполните расчет сценария")
            scenario_id = p.impact_scenario_id
        summary = self.analysis.get_scenario_summary(scenario_id)
        if summary.status != ScenarioStatus.CALCULATED or summary.proposal_id != proposal_id:
            raise PreconditionError("Анализ влияния неактуален: выполните расчет сценария заново")
        with self.db.session() as s:
            repo = RatePolicyRepository(s)
            p = self._proposal(repo, proposal_id, for_update=True)
            if p.status != ProposalStatus.DRAFT.value or p.impact_scenario_id != scenario_id:
                raise PreconditionError("Предложение изменилось во время проверки анализа")
            p.status, p.submitted_at = ProposalStatus.SUBMITTED.value, datetime.now(timezone.utc)
            product = repo.get_product(p.product_id)
            result = proposal_dto(p)
            payload = {"proposal_id": p.id, "product_id": p.product_id, "product_name": product.name,
                       "author_id": p.author_id, "current_rate": p.current_rate,
                       "proposed_rate": p.proposed_rate, "effective_from": p.effective_from,
                       "impact_scenario_id": p.impact_scenario_id}
            publish_on_commit(self.events, s, "RateProposalSubmitted", proposal_id, PRODUCER, payload)
        return result

    def decide_proposal(self, actor: Actor, proposal_id: uuid.UUID, decision: DecisionType,
                        comment: Optional[str]) -> ProposalDTO:
        require_role(actor, UserRole.ALCO_MEMBER, action="принятие решений по предложениям")
        comment = (comment or "").strip() or None
        with self.db.session() as s:
            p = self._proposal(RatePolicyRepository(s), proposal_id)
            if p.author_id == actor.user_id:
                raise ForbiddenError("Автор не может принимать решение по собственному предложению")
            if p.status != ProposalStatus.SUBMITTED.value:
                raise PreconditionError(f"Решение принимается только по предложению на рассмотрении "
                                        f"(текущий статус {p.status})")
            if decision == DecisionType.REJECT and (not comment or len(comment) < 5):
                raise ValidationError("При отклонении необходимо указать причину в комментарии", field="comment")
            scenario_id = p.impact_scenario_id
            if decision == DecisionType.APPROVE and p.effective_from <= date.today():
                raise PreconditionError("Дата вступления в силу уже наступила: предложение нужно доработать")
        if decision == DecisionType.APPROVE:
            summary = self.analysis.get_scenario_summary(scenario_id)
            if summary.status != ScenarioStatus.CALCULATED:
                raise PreconditionError("Анализ влияния устарел: ставка продукта изменилась после расчета")

        now = datetime.now(timezone.utc)
        with self.db.session() as s:
            repo = RatePolicyRepository(s)
            p = self._proposal(repo, proposal_id, for_update=True)
            if p.status != ProposalStatus.SUBMITTED.value or p.impact_scenario_id != scenario_id:
                raise PreconditionError("Предложение изменилось во время принятия решения")
            product = repo.get_product(p.product_id)
            repo.add(ProposalDecision(proposal_id=p.id, reviewer_id=actor.user_id, decision=decision.value,
                                      comment=comment, decided_at=now))
            p.decided_at = now
            old_rate = None
            if decision == DecisionType.APPROVE:
                if repo.versions_from(p.product_id, p.effective_from):
                    raise PreconditionError("На эту или более позднюю дату уже запланирована другая ставка")
                current = repo.open_version(p.product_id)
                if current is not None:
                    old_rate = current.rate
                    current.effective_to = p.effective_from - timedelta(days=1)
                repo.add(RateVersion(product_id=p.product_id, rate=p.proposed_rate,
                                     effective_from=p.effective_from, effective_to=None,
                                     proposal_id=p.id, created_at=now))
                p.status = ProposalStatus.APPROVED.value
            else:
                p.status = ProposalStatus.REJECTED.value
            s.flush()
            result = proposal_dto(p)
            decided = {"proposal_id": p.id, "product_id": p.product_id, "author_id": p.author_id,
                       "reviewer_id": actor.user_id, "decision": decision.value, "comment": comment}
            changed = {"product_id": p.product_id, "product_code": product.code,
                       "product_type": product.product_type, "benchmark_code": product.benchmark_code,
                       "old_rate": old_rate, "new_rate": p.proposed_rate, "effective_from": p.effective_from,
                       "proposal_id": p.id}
            publish_on_commit(self.events, s, "RateProposalDecided", proposal_id, PRODUCER, decided)
            if decision == DecisionType.APPROVE:
                publish_on_commit(self.events, s, "ProductRateChanged", result.product_id, PRODUCER, changed)
        return result

    def handle_impact_scenario_calculated(self, scenario_id: uuid.UUID, proposal_id: Optional[uuid.UUID],
                                          nii_delta: Optional[Decimal], nim_delta: Optional[Decimal], *,
                                          proposal_terms: Optional[tuple[Decimal, date]] = None) -> None:
        if proposal_id is None:
            return
        with self.db.session() as s:
            p = RatePolicyRepository(s).get_proposal(proposal_id, for_update=True)
            if p is None or p.status not in (ProposalStatus.DRAFT.value, ProposalStatus.APPROVED.value,
                                             ProposalStatus.REJECTED.value, ProposalStatus.SUBMITTED.value):
                return
            if p.status != ProposalStatus.DRAFT.value and p.impact_scenario_id is not None:
                return
            if proposal_terms is not None and (p.proposed_rate, p.effective_from) != proposal_terms:
                return
            p.impact_scenario_id = scenario_id
            p.impact_nii_delta = nii_delta.quantize(Decimal("0.01")) if nii_delta is not None else None
            p.impact_nim_delta = nim_delta.quantize(SPREAD_Q) if nim_delta is not None else None

    def on_impact_scenario_calculated(self, event) -> None:
        pl = event.payload
        proposal_terms = None
        if "proposal_rate" in pl and "proposal_effective_from" in pl:
            proposal_terms = (Decimal(pl["proposal_rate"]), date.fromisoformat(pl["proposal_effective_from"]))
        self.handle_impact_scenario_calculated(
            uuid.UUID(pl["scenario_id"]), uuid.UUID(pl["proposal_id"]) if pl.get("proposal_id") else None,
            Decimal(pl["nii_delta"]) if pl.get("nii_delta") else None,
            Decimal(pl["nim_delta"]) if pl.get("nim_delta") else None, proposal_terms=proposal_terms)
