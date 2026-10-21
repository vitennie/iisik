import uuid
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.services.impact_analysis.models import ImpactScenario, ScenarioRateChange, ScenarioResult


class AnalysisRepository:
    def __init__(self, session: Session):
        self.s = session

    def get(self, scenario_id: uuid.UUID) -> Optional[ImpactScenario]:
        return self.s.get(ImpactScenario, scenario_id)

    def list_scenarios(self, scenario_type: Optional[str] = None, status: Optional[str] = None,
             proposal_id: Optional[uuid.UUID] = None) -> list[ImpactScenario]:
        q = select(ImpactScenario).order_by(ImpactScenario.created_at.desc())
        if scenario_type:
            q = q.where(ImpactScenario.scenario_type == scenario_type)
        if status:
            q = q.where(ImpactScenario.status == status)
        if proposal_id:
            q = q.where(ImpactScenario.proposal_id == proposal_id)
        return list(self.s.scalars(q))

    def rate_changes(self, scenario_id: uuid.UUID) -> list[ScenarioRateChange]:
        return list(self.s.scalars(select(ScenarioRateChange).where(ScenarioRateChange.scenario_id == scenario_id)))

    def results(self, scenario_id: uuid.UUID, product_id: Optional[uuid.UUID] = None,
                bank_only: bool = False) -> list[ScenarioResult]:
        q = select(ScenarioResult).where(ScenarioResult.scenario_id == scenario_id)
        if product_id:
            q = q.where(ScenarioResult.product_id == product_id)
        if bank_only:
            q = q.where(ScenarioResult.product_id.is_(None))
        return list(self.s.scalars(q.order_by(ScenarioResult.product_id.is_(None), ScenarioResult.metric)))

    def forecast_scenarios_with_product(self, product_id: uuid.UUID) -> list[ImpactScenario]:
        q = (select(ImpactScenario).join(ScenarioRateChange)
             .where(ImpactScenario.scenario_type == "FORECAST",
                    ImpactScenario.status == "CALCULATED",
                    ScenarioRateChange.product_id == product_id))
        return list(self.s.scalars(q).unique())

    def add(self, obj) -> None:
        self.s.add(obj)
