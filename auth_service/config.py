import os
from dataclasses import dataclass


@dataclass(frozen=True)
class AuthSettings:
    database_url: str
    redis_url: str
    jwt_secret: str
    jwt_issuer: str
    access_token_ttl: int
    session_ttl: int
    max_failed_logins: int
    lockout_seconds: int
    service_token: str
    password_iterations: int
    seed_on_startup: bool


def load_settings() -> AuthSettings:
    env = os.getenv
    return AuthSettings(
        database_url=env("AUTH_DATABASE_URL", "postgresql+psycopg://ratemon:ratemon@localhost:5433/auth_db"),
        redis_url=env("REDIS_URL", "redis://localhost:6379/0"),
        jwt_secret=env("JWT_SECRET", "dev-secret-change-me-0123456789abcdef"),
        jwt_issuer=env("JWT_ISSUER", "ratemon-auth"),
        access_token_ttl=int(env("ACCESS_TOKEN_TTL", "28800")),
        session_ttl=int(env("SESSION_TTL", "1800")),
        max_failed_logins=int(env("MAX_FAILED_LOGINS", "5")),
        lockout_seconds=int(env("LOGIN_LOCKOUT_SECONDS", "900")),
        service_token=env("SERVICE_TOKEN", "dev-service-token"),
        password_iterations=int(env("PASSWORD_ITERATIONS", "600000")),
        seed_on_startup=env("SEED_ON_STARTUP", "true").lower() == "true",
    )
