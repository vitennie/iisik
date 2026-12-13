import logging
import time
from dataclasses import dataclass

from typing import Optional

import httpx
from sqlalchemy.exc import OperationalError

from app.clients.auth import AuthServiceClient
from app.clients.events import InMemoryEventBus
from app.clients.interfaces import (AuthClient, FinancialMetricsClient, ImpactAnalysisClient, MarketDataClient,
                                    MonitoringClient, RatePolicyClient, UserServiceClient)
from app.clients.stubs import (FinancialMetricsStub, ImpactAnalysisStub, MarketDataStub, MonitoringStub,
                               RatePolicyStub)
from app.config import SERVICE_DATABASES, Settings
from app.services.financial_metrics import models as finance_models
from app.services.financial_metrics import seed as finance_seed
from app.services.financial_metrics.service import FinancialMetricsService
from app.services.impact_analysis import models as analysis_models
from app.services.impact_analysis import seed as analysis_seed
from app.services.impact_analysis.service import ImpactAnalysisService
from app.services.market_data import models as market_models
from app.services.market_data import seed as market_seed
from app.services.market_data.service import MarketDataService
from app.services.monitoring import models as monitoring_models
from app.services.monitoring import seed as monitoring_seed
from app.services.monitoring.service import MonitoringService
from app.services.rate_policy import models as rate_models
from app.services.rate_policy import seed as rate_seed
from app.services.rate_policy.service import RatePolicyService
from app.shared.db import ServiceDatabase

log = logging.getLogger("ratemon")

_BASES = {
    "market_data": market_models.Base,
    "rate_policy": rate_models.Base,
    "financial_metrics": finance_models.Base,
    "impact_analysis": analysis_models.Base,
    "monitoring": monitoring_models.Base,
}


@dataclass(frozen=True)
class GatewayClients:
    auth: AuthClient
    users: UserServiceClient
    market: MarketDataClient
    rate_policy: RatePolicyClient
    finance: FinancialMetricsClient
    analysis: ImpactAnalysisClient
    monitoring: MonitoringClient


class Container:
    def __init__(self, settings: Settings, auth_http: Optional[httpx.Client] = None, network: bool = False):
        self.settings = settings
        self.unavailable: set[str] = set()
        self.dbs = {name: ServiceDatabase(SERVICE_DATABASES[name], settings.database_url(name),
                                          _BASES[name], settings.echo_sql)
                    for name in SERVICE_DATABASES}

        http = auth_http or httpx.Client(base_url=settings.auth_url, timeout=settings.auth_timeout)
        self.auth_client = AuthServiceClient(http, settings.service_token)
        self.users_client: UserServiceClient = self.auth_client

        if network:
            from app.clients.network import client
            from app.clients.kafka_bus import KafkaEventBus
            self.market_client = client("market_data", service_token=settings.service_token)
            self.rate_policy_client = client("rate_policy", service_token=settings.service_token)
            self.finance_client = client("financial_metrics", service_token=settings.service_token)
            self.analysis_client = client("impact_analysis", service_token=settings.service_token)
            self.monitoring_client = client("monitoring", service_token=settings.service_token)
            self.events = KafkaEventBus(self.dbs)
        else:
            self.market_client = MarketDataStub(lambda: self._service("market_data"))
            self.rate_policy_client = RatePolicyStub(lambda: self._service("rate_policy"))
            self.finance_client = FinancialMetricsStub(lambda: self._service("financial_metrics"))
            self.analysis_client = ImpactAnalysisStub(lambda: self._service("impact_analysis"))
            self.monitoring_client = MonitoringStub(lambda: self._service("monitoring"))
            self.events = InMemoryEventBus()

        self.services = {
            "market_data": MarketDataService(self.dbs["market_data"], self.events),
            "rate_policy": RatePolicyService(self.dbs["rate_policy"], self.market_client, self.analysis_client,
                                             self.events),
            "financial_metrics": FinancialMetricsService(self.dbs["financial_metrics"], self.rate_policy_client,
                                                         self.events),
            "impact_analysis": ImpactAnalysisService(self.dbs["impact_analysis"], self.rate_policy_client,
                                                     self.finance_client, self.events),
            "monitoring": MonitoringService(self.dbs["monitoring"], self.rate_policy_client, self.users_client),
        }
        self._subscribe()

    def _subscribe(self) -> None:
        rp, ia, mon = self.services["rate_policy"], self.services["impact_analysis"], self.services["monitoring"]
        sub = self.events.subscribe
        sub("IndicatorValueRecorded", "monitoring-service", mon.on_indicator_value_recorded)
        sub("PeriodMetricsCalculated", "monitoring-service", mon.on_period_metrics_calculated)
        sub("RateProposalSubmitted", "monitoring-service", mon.on_rate_proposal_submitted)
        sub("RateProposalDecided", "monitoring-service", mon.on_rate_proposal_decided)
        sub("ProductRateChanged", "monitoring-service", mon.on_product_rate_changed)
        sub("ProductRateChanged", "impact-analysis-service", ia.on_product_rate_changed)
        sub("ImpactScenarioCalculated", "rate-policy-service", rp.on_impact_scenario_calculated)
        sub("ImpactScenarioCalculated", "monitoring-service", mon.on_impact_scenario_calculated)

    def _service(self, name: str):
        return None if name in self.unavailable else self.services[name]

    def gateway_clients(self) -> GatewayClients:
        return GatewayClients(auth=self.auth_client, users=self.users_client, market=self.market_client,
                              rate_policy=self.rate_policy_client, finance=self.finance_client,
                              analysis=self.analysis_client, monitoring=self.monitoring_client)

    def init_schemas(self, retries: int = 30, delay: float = 2.0, *, event_tables: bool = False) -> None:
        for name, db in self.dbs.items():
            for attempt in range(1, retries + 1):
                try:
                    db.create_schema()
                    if event_tables:
                        from app.clients.event_store import EventStoreBase
                        EventStoreBase.metadata.create_all(db.engine)
                    log.info("Схема БД %s готова", db.name)
                    break
                except OperationalError:
                    if attempt == retries:
                        raise
                    log.warning("БД %s недоступна, попытка %s/%s", db.name, attempt, retries)
                    time.sleep(delay)

    def seed(self) -> None:
        self.events.paused = True
        try:
            self._seed_all()
        finally:
            self.events.paused = False
            self.events.journal.clear()
        log.info("Тестовые данные загружены")

    def _seed_all(self) -> None:
        s = self.services
        market_seed.seed(self.dbs["market_data"])
        rate_seed.seed(self.dbs["rate_policy"], self.market_client)
        finance_seed.seed(s["financial_metrics"], self.rate_policy_client)
        for sc in analysis_seed.seed(s["impact_analysis"]):
            s["rate_policy"].handle_impact_scenario_calculated(sc.id, sc.proposal_id, sc.nii_delta, sc.nim_delta)
        monitoring_seed.seed(s["monitoring"], self.market_client, self.finance_client)
