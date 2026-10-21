import os
from dataclasses import dataclass

SERVICE_DATABASES = {
    "market_data": "market_db",
    "rate_policy": "rate_policy_db",
    "financial_metrics": "finance_db",
    "impact_analysis": "analysis_db",
    "monitoring": "monitoring_db",
}


@dataclass(frozen=True)
class Settings:
    database_url_template: str
    seed_on_startup: bool
    echo_sql: bool
    auth_url: str = "http://localhost:8001"
    service_token: str = "dev-service-token"
    auth_timeout: float = 5.0

    def database_url(self, service: str) -> str:
        return self.database_url_template.format(db=SERVICE_DATABASES[service])


def load_settings() -> Settings:
    return Settings(
        database_url_template=os.getenv(
            "DATABASE_URL_TEMPLATE",
            "postgresql+psycopg://ratemon:ratemon@localhost:5432/{db}",
        ),
        seed_on_startup=os.getenv("SEED_ON_STARTUP", "true").lower() == "true",
        echo_sql=os.getenv("ECHO_SQL", "false").lower() == "true",
        auth_url=os.getenv("AUTH_URL", "http://localhost:8001"),
        service_token=os.getenv("SERVICE_TOKEN", "dev-service-token"),
        auth_timeout=float(os.getenv("AUTH_TIMEOUT", "5")),
    )
