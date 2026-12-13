import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Optional, Sequence

from app.clients.dto import (BankPeriodMetricsDTO, ImpactPreviewDTO, RateChangeDTO, ScenarioDTO,
                             ScenarioFilterDTO, ScenarioRateChangeDTO, ScenarioResultDTO,
                             ScenarioSummaryDTO, SortDTO)
from app.clients.events import EventPublisher, publish_on_commit
from app.clients.interfaces import FinancialMetricsClient, RatePolicyClient
from app.services.impact_analysis.models import ImpactScenario, ScenarioRateChange, ScenarioResult
from app.services.impact_analysis.repository import AnalysisRepository
from app.shared.db import ServiceDatabase
from app.shared.enums import (ImpactMetric, PeriodStatus, ProductKind, ProposalStatus, ScenarioStatus, ScenarioType,
                              SortDirection, UserRole)
from app.shared.errors import ForbiddenError, NotFoundError, PreconditionError, ValidationError
from app.shared.ids import stable_id
from app.shared.security import Actor, require_role

MONEY = Decimal("0.01")
PCT = Decimal("0.0001")
MAX_HORIZON = 36
PRODUCER = "impact-analysis-service"


def _pct(base: Decimal, delta: Decimal) -> Optional[Decimal]:
    return (delta / base * 100).quantize(PCT) if base else None


def _row(product_id, metric: ImpactMetric, base: Decimal, projected: Decimal, q=MONEY) -> ScenarioResultDTO:
    base, projected = base.quantize(q), projected.quantize(q)
    delta = projected - base
    return ScenarioResultDTO(product_id=product_id, metric=metric, base_value=base,
                             projected_value=projected, delta=delta, delta_pct=_pct(base, delta))


def calculate_forecast(changes: Sequence[ScenarioRateChangeDTO], metrics: BankPeriodMetricsDTO,
                       horizon: int) -> list[ScenarioResultDTO]:
    h = Decimal(horizon)
    results: list[ScenarioResultDTO] = []
    d_income = d_expense = d_assets = Decimal("0")
    for c in changes:
        i0 = c.base_balance * c.current_rate / 100 * h / 12
        i1 = c.base_balance * (1 + c.volume_change_pct / 100) * c.new_rate / 100 * h / 12
        if c.product_type == ProductKind.LOAN:
            metric = ImpactMetric.INTEREST_INCOME
            d_income += i1 - i0
            d_assets += c.base_balance * c.volume_change_pct / 100
        else:
            metric = ImpactMetric.INTEREST_EXPENSE
            d_expense += i1 - i0
        results.append(_row(c.product_id, metric, i0, i1))

    base_income = metrics.interest_income * h
    base_expense = metrics.interest_expense * h
    base_nii = base_income - base_expense
    proj_nii = base_nii + d_income - d_expense
    proj_nim = proj_nii * 12 / h / (metrics.avg_earning_assets + d_assets) * 100
    results += [
        _row(None, ImpactMetric.INTEREST_INCOME, base_income, base_income + d_income),
        _row(None, ImpactMetric.INTEREST_EXPENSE, base_expense, base_expense + d_expense),
        _row(None, ImpactMetric.NII, base_nii, proj_nii),
        _row(None, ImpactMetric.NIM, metrics.nim, proj_nim, q=PCT),
    ]
    return results


def calculate_retrospective(product_id: uuid.UUID, product_type: ProductKind,
                            b0: Decimal, a0: Decimal, i0: Decimal,
                            b1: Decimal, a1: Decimal, i1: Decimal) -> list[ScenarioResultDTO]:
    rate_effect = b1 * (a1 - a0) / 1200
    volume_effect = (b1 - b0) * a0 / 1200
    sign = 1 if product_type == ProductKind.LOAN else -1
    metric = ImpactMetric.INTEREST_INCOME if product_type == ProductKind.LOAN else ImpactMetric.INTEREST_EXPENSE
    zero = Decimal("0")
    return [
        _row(product_id, ImpactMetric.AVG_BALANCE, b0, b1),
        _row(product_id, ImpactMetric.AVG_RATE, a0, a1, q=PCT),
        _row(product_id, metric, i0, i1),
        _row(product_id, ImpactMetric.RATE_EFFECT, zero, rate_effect),
        _row(product_id, ImpactMetric.VOLUME_EFFECT, zero, volume_effect),
        _row(None, ImpactMetric.NII, sign * i0, sign * i1),
    ]


def _bank_delta(results: Sequence, metric: ImpactMetric) -> Optional[Decimal]:
    for r in results:
        if r.product_id is None and str(r.metric) == metric.value:
            return r.delta
    return None


def change_dto(c: ScenarioRateChange) -> ScenarioRateChangeDTO:
    return ScenarioRateChangeDTO(product_id=c.product_id, product_type=ProductKind(c.product_type),
                                 base_balance=c.base_balance, current_rate=c.current_rate,
                                 new_rate=c.new_rate, volume_change_pct=c.volume_change_pct)


def result_dto(r: ScenarioResult) -> ScenarioResultDTO:
    return ScenarioResultDTO(product_id=r.product_id, metric=ImpactMetric(r.metric), base_value=r.base_value,
                             projected_value=r.projected_value, delta=r.delta, delta_pct=r.delta_pct)


def scenario_dto(sc: ImpactScenario, bank_results: Sequence[ScenarioResult],
                 results: Optional[list[ScenarioResultDTO]] = None) -> ScenarioDTO:
    return ScenarioDTO(
        id=sc.id, name=sc.name, scenario_type=ScenarioType(sc.scenario_type),
        status=ScenarioStatus(sc.status), base_period_id=sc.base_period_id,
        compare_period_id=sc.compare_period_id, horizon_months=sc.horizon_months,
        proposal_id=sc.proposal_id, author_id=sc.author_id, created_at=sc.created_at,
        calculated_at=sc.calculated_at,
        nii_delta=_bank_delta(bank_results, ImpactMetric.NII),
        nim_delta=_bank_delta(bank_results, ImpactMetric.NIM), results=results or [])


class ImpactAnalysisService:
    def __init__(self, db: ServiceDatabase, rate_policy: RatePolicyClient, finance: FinancialMetricsClient,
                 events: EventPublisher):
        self.db = db
        self.rate_policy = rate_policy
        self.finance = finance
        self.events = events

    def list_scenarios(self, flt: ScenarioFilterDTO = ScenarioFilterDTO(),
                       sort: Optional[SortDTO] = None) -> list[ScenarioDTO]:
        with self.db.session() as s:
            repo = AnalysisRepository(s)
            items = repo.list_scenarios(flt.scenario_type.value if flt.scenario_type else None,
                                        flt.status.value if flt.status else None, flt.proposal_id)
            result = [scenario_dto(sc, repo.results(sc.id, bank_only=True)) for sc in items]
        if sort:
            desc = sort.direction == SortDirection.DESC
            if sort.field == "NII_DELTA":
                result.sort(key=lambda d: (d.nii_delta is None, -(d.nii_delta or 0) if desc else (d.nii_delta or 0)))
            else:
                result.sort(key=lambda d: d.created_at, reverse=desc)
        return result

    def get_scenario(self, scenario_id: uuid.UUID, *, include_results: bool = True) -> ScenarioDTO:
        with self.db.session() as s:
            repo = AnalysisRepository(s)
            sc = repo.get(scenario_id)
            if sc is None:
                raise NotFoundError("Сценарий анализа", scenario_id)
            results = repo.results(sc.id, bank_only=not include_results)
            return scenario_dto(sc, results, [result_dto(row) for row in results] if include_results else None)

    def get_scenario_summary(self, scenario_id: uuid.UUID) -> ScenarioSummaryDTO:
        sc = self.get_scenario(scenario_id, include_results=False)
        return ScenarioSummaryDTO(id=sc.id, scenario_type=sc.scenario_type, status=sc.status,
                                  proposal_id=sc.proposal_id, nii_delta=sc.nii_delta, nim_delta=sc.nim_delta)

    def list_rate_changes(self, scenario_id: uuid.UUID) -> list[ScenarioRateChangeDTO]:
        with self.db.session() as s:
            return [change_dto(c) for c in AnalysisRepository(s).rate_changes(scenario_id)]

    def list_results(self, scenario_id: uuid.UUID, product_id: Optional[uuid.UUID] = None) -> list[ScenarioResultDTO]:
        with self.db.session() as s:
            repo = AnalysisRepository(s)
            if repo.get(scenario_id) is None:
                raise NotFoundError("Сценарий анализа", scenario_id)
            return [result_dto(r) for r in repo.results(scenario_id, product_id)]

    def _prepare_forecast(self, base_period_id: uuid.UUID, horizon: int, changes: Sequence[RateChangeDTO],
                          rates_on: date) -> tuple[list[ScenarioRateChangeDTO], BankPeriodMetricsDTO]:
        if not 1 <= horizon <= MAX_HORIZON:
            raise ValidationError(f"Горизонт прогноза должен быть от 1 до {MAX_HORIZON} месяцев",
                                  field="horizonMonths")
        if not changes:
            raise ValidationError("Не указано ни одного изменения ставки", field="changes")
        ids = [c.product_id for c in changes]
        if len(set(ids)) != len(ids):
            raise ValidationError("Продукт указан в сценарии несколько раз", field="changes")
        for c in changes:
            if not Decimal("0") <= c.new_rate <= Decimal("100"):
                raise ValidationError("Ставка должна быть в диапазоне от 0 до 100 %", field="newRate")
            if c.volume_change_pct <= Decimal("-100"):
                raise ValidationError("Изменение объема должно быть больше −100 %", field="volumeChangePct")

        period = self.finance.get_period(base_period_id)
        if period.status != PeriodStatus.CLOSED:
            raise PreconditionError(f"Базовый период {period.label} не закрыт: показатели не рассчитаны")
        metrics = self.finance.get_bank_metrics(base_period_id)
        if metrics is None:
            raise PreconditionError(f"Для периода {period.label} не рассчитаны показатели банка")
        rates = {r.product_id: r for r in self.rate_policy.get_current_rates(ids, rates_on)}
        facts = {f.product_id: f for f in self.finance.get_period_facts(base_period_id, ids)}

        prepared = []
        for c in changes:
            if c.product_id not in rates:
                raise PreconditionError(f"У продукта {c.product_id} нет действующей ставки на {rates_on}")
            if c.product_id not in facts:
                raise PreconditionError(f"Нет фактических данных по продукту {c.product_id} за период {period.label}")
            r, f = rates[c.product_id], facts[c.product_id]
            prepared.append(ScenarioRateChangeDTO(product_id=c.product_id, product_type=r.product_type,
                                                  base_balance=f.avg_balance, current_rate=r.rate,
                                                  new_rate=c.new_rate, volume_change_pct=c.volume_change_pct))
        return prepared, metrics

    def preview(self, base_period_id: uuid.UUID, horizon_months: int, changes: Sequence[RateChangeDTO],
                rates_on: Optional[date] = None) -> ImpactPreviewDTO:
        prepared, metrics = self._prepare_forecast(base_period_id, horizon_months, changes,
                                                   rates_on or date.today())
        results = calculate_forecast(prepared, metrics, horizon_months)
        return ImpactPreviewDTO(horizon_months=horizon_months, results=results,
                                nii_delta=_bank_delta(results, ImpactMetric.NII) or Decimal("0"),
                                nim_delta=_bank_delta(results, ImpactMetric.NIM) or Decimal("0"))

    def _save(self, key: Optional[str], name: str, stype: ScenarioType, base_period_id, compare_period_id, horizon,
              proposal_id, author_id, created_at: datetime, changes, results, publish: bool,
              proposal_terms: Optional[tuple[Decimal, date]] = None) -> ScenarioDTO:
        sid = stable_id(f"scenario:{key}") if key else uuid.uuid4()
        rid = (lambda kind, i: stable_id(f"{key}:{kind}:{i}")) if key else (lambda kind, i: uuid.uuid4())
        with self.db.session() as s:
            repo = AnalysisRepository(s)
            sc = ImpactScenario(id=sid, name=name, scenario_type=stype.value,
                                status=ScenarioStatus.CALCULATED.value, base_period_id=base_period_id,
                                compare_period_id=compare_period_id, horizon_months=horizon,
                                proposal_id=proposal_id, author_id=author_id, created_at=created_at,
                                calculated_at=created_at)
            repo.add(sc)
            s.flush()
            for i, c in enumerate(changes):
                repo.add(ScenarioRateChange(id=rid("change", i), scenario_id=sid,
                                            product_id=c.product_id, product_type=c.product_type.value,
                                            base_balance=c.base_balance, current_rate=c.current_rate,
                                            new_rate=c.new_rate, volume_change_pct=c.volume_change_pct))
            for i, r in enumerate(results):
                repo.add(ScenarioResult(id=rid("result", i), scenario_id=sid,
                                        product_id=r.product_id, metric=r.metric.value, base_value=r.base_value,
                                        projected_value=r.projected_value, delta=r.delta, delta_pct=r.delta_pct))
            s.flush()
            scenario = scenario_dto(sc, repo.results(sid, bank_only=True), list(results))
            if publish:
                self._publish_calculated(s, scenario, proposal_terms)
            return scenario

    def save_forecast(self, key: Optional[str], name: str, base_period_id: uuid.UUID, horizon_months: int,
                     author_id: uuid.UUID, changes: Sequence[RateChangeDTO],
                     proposal_id: Optional[uuid.UUID] = None, rates_on: Optional[date] = None,
                     created_at: Optional[datetime] = None, *, publish: bool = False,
                     proposal_terms: Optional[tuple[Decimal, date]] = None) -> ScenarioDTO:
        created_at = created_at or datetime.now(timezone.utc)
        prepared, metrics = self._prepare_forecast(base_period_id, horizon_months, changes,
                                                   rates_on or created_at.date())
        results = calculate_forecast(prepared, metrics, horizon_months)
        return self._save(key, name, ScenarioType.FORECAST, base_period_id, None, horizon_months,
                          proposal_id, author_id, created_at, prepared, results, publish, proposal_terms)

    def save_retrospective(self, key: Optional[str], name: str, product_id: uuid.UUID, period_before_id: uuid.UUID,
                          period_after_id: uuid.UUID, author_id: uuid.UUID,
                          created_at: Optional[datetime] = None, *, publish: bool = False) -> ScenarioDTO:
        created_at = created_at or datetime.now(timezone.utc)
        before = self.finance.get_period(period_before_id)
        after = self.finance.get_period(period_after_id)
        if before.period_start >= after.period_start:
            raise ValidationError("Период «до» должен предшествовать периоду «после»")
        if before.status != PeriodStatus.CLOSED or after.status != PeriodStatus.CLOSED:
            raise PreconditionError("Оба периода должны быть закрыты")
        product = self.rate_policy.get_product(product_id)
        self.rate_policy.get_rate_history(product_id, before.period_start, after.period_end)
        f0 = self.finance.get_period_facts(period_before_id, [product_id])
        f1 = self.finance.get_period_facts(period_after_id, [product_id])
        if not f0 or not f1:
            raise PreconditionError("Нет фактических данных по продукту за выбранные периоды")
        f0, f1 = f0[0], f1[0]
        results = calculate_retrospective(product_id, product.product_type, f0.avg_balance, f0.avg_rate,
                                          f0.interest_amount, f1.avg_balance, f1.avg_rate, f1.interest_amount)
        return self._save(key, name, ScenarioType.RETROSPECTIVE, period_before_id, period_after_id, 1,
                          None, author_id, created_at, [], results, publish)

    def run_forecast(self, actor: Actor, name: str, base_period_id: uuid.UUID, horizon_months: int,
                     changes: Sequence[RateChangeDTO], proposal_id: Optional[uuid.UUID] = None) -> ScenarioDTO:
        require_role(actor, UserRole.RATE_MANAGER, UserRole.ANALYST, action="расчет сценариев влияния")
        if len((name or "").strip()) < 5:
            raise ValidationError("Наименование сценария должно содержать не менее 5 символов", field="name")
        proposal_terms = None
        if proposal_id is not None:
            proposal = self.rate_policy.get_proposal(proposal_id)
            if proposal.status != ProposalStatus.DRAFT:
                raise PreconditionError("Сценарий можно прикрепить только к черновику предложения")
            if proposal.author_id != actor.user_id:
                raise ForbiddenError("Прикрепить сценарий к предложению может только автор предложения")
            linked = next((c for c in changes if c.product_id == proposal.product_id), None)
            if linked is None or linked.new_rate.quantize(Decimal("0.001")) != proposal.proposed_rate:
                raise ValidationError("Сценарий для предложения должен содержать изменение ставки его продукта "
                                      f"до {proposal.proposed_rate} %", field="changes")
            proposal_terms = (proposal.proposed_rate, proposal.effective_from)
        return self.save_forecast(None, name.strip(), base_period_id, horizon_months, actor.user_id,
                                  changes, proposal_id=proposal_id, publish=True, proposal_terms=proposal_terms)

    def run_retrospective(self, actor: Actor, name: str, product_id: uuid.UUID, period_before_id: uuid.UUID,
                          period_after_id: uuid.UUID) -> ScenarioDTO:
        require_role(actor, UserRole.ANALYST, action="ретроспективный анализ")
        if len((name or "").strip()) < 5:
            raise ValidationError("Наименование сценария должно содержать не менее 5 символов", field="name")
        return self.save_retrospective(None, name.strip(), product_id, period_before_id, period_after_id,
                                       actor.user_id, publish=True)

    def _publish_calculated(self, session, sc: ScenarioDTO, proposal_terms: Optional[tuple[Decimal, date]]) -> None:
        payload = {"scenario_id": sc.id, "scenario_type": sc.scenario_type, "proposal_id": sc.proposal_id,
                   "author_id": sc.author_id, "name": sc.name, "horizon_months": sc.horizon_months,
                   "nii_delta": sc.nii_delta, "nim_delta": sc.nim_delta}
        if proposal_terms is not None:
            payload["proposal_rate"], payload["proposal_effective_from"] = proposal_terms
        publish_on_commit(self.events, session, "ImpactScenarioCalculated", sc.id, PRODUCER, payload)

    def handle_product_rate_changed(self, product_id: uuid.UUID, new_rate: Decimal) -> int:
        with self.db.session() as s:
            repo = AnalysisRepository(s)
            changed = 0
            for sc in repo.forecast_scenarios_with_product(product_id):
                if any(c.product_id == product_id and c.current_rate != new_rate for c in sc.rate_changes):
                    sc.status = ScenarioStatus.OUTDATED.value
                    changed += 1
            return changed

    def on_product_rate_changed(self, event) -> None:
        self.handle_product_rate_changed(uuid.UUID(event.payload["product_id"]),
                                         Decimal(event.payload["new_rate"]))
