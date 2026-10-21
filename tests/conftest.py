import os
from dataclasses import replace

import pytest

os.environ["DATABASE_URL_TEMPLATE"] = "sqlite://"
os.environ["SEED_ON_STARTUP"] = "true"

from auth_service.config import AuthSettings
from auth_service.seed import DEMO_PASSWORD

SERVICE_TOKEN = "test-service-token"
AUTH_SETTINGS = AuthSettings(
    database_url="sqlite://", redis_url="", jwt_secret="test-jwt-secret-0123456789abcdef0123",
    jwt_issuer="ratemon-auth", access_token_ttl=3600, session_ttl=600, max_failed_logins=3,
    lockout_seconds=60, service_token=SERVICE_TOKEN, password_iterations=1000, seed_on_startup=True)


def make_auth_app(settings: AuthSettings = AUTH_SETTINGS):
    import fakeredis
    from auth_service.main import build_service, create_app
    return create_app(build_service(settings, fakeredis.FakeRedis(decode_responses=True)))


def make_container(auth_app=None):
    from fastapi.testclient import TestClient
    from app.bootstrap import Container
    from app.config import load_settings
    http = TestClient(auth_app or make_auth_app(), base_url="http://auth")
    c = Container(replace(load_settings(), service_token=SERVICE_TOKEN), auth_http=http)
    c.init_schemas(retries=1)
    c.seed()
    return c


@pytest.fixture(scope="session")
def container():
    return make_container()


@pytest.fixture
def fresh():
    return make_container()


@pytest.fixture
def auth_client():
    from fastapi.testclient import TestClient
    return TestClient(make_auth_app(), base_url="http://auth")


def _gateway():
    from fastapi.testclient import TestClient
    from app.main import create_app
    return TestClient(create_app(make_container))


@pytest.fixture(scope="session")
def client():
    with _gateway() as c:
        yield c


@pytest.fixture
def fresh_client():
    with _gateway() as c:
        yield c


LOGIN = "mutation($i: LoginInput!) { login(input: $i) { accessToken sessionId user { role } } }"


def login(client, user: str, password: str = DEMO_PASSWORD) -> str:
    data = client.post("/graphql", json={"query": LOGIN, "variables": {"i": {"login": user, "password": password}}})
    body = data.json()
    assert "errors" not in body, body
    return body["data"]["login"]["accessToken"]


def gql(client, query: str, variables: dict | None = None, user: str | None = None,
        token: str | None = None) -> dict:
    if user and not token:
        token = login(client, user)
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    r = client.post("/graphql", json={"query": query, "variables": variables or {}}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def code(data: dict) -> str:
    return data["errors"][0]["extensions"]["code"]
