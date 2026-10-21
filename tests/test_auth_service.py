from dataclasses import replace

import jwt
import pytest
from fastapi.testclient import TestClient

from auth_service import tokens
from auth_service.passwords import hash_password, policy_error, verify_password
from auth_service.seed import DEMO_PASSWORD, user_id
from tests.conftest import AUTH_SETTINGS, SERVICE_TOKEN, make_auth_app

INTERNAL = {"X-Service-Token": SERVICE_TOKEN}


def _login(c, login="rate_manager", password=DEMO_PASSWORD):
    return c.post("/auth/login", json={"login": login, "password": password})


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_password_hashing():
    h1, h2 = hash_password("Secret123", 1000), hash_password("Secret123", 1000)
    assert h1.startswith("pbkdf2_sha256$1000$") and h1 != h2
    assert verify_password("Secret123", h1) and not verify_password("Secret124", h1)
    assert policy_error("short1") and policy_error("onlyletters") and policy_error("Pass2026word") is None


def test_login_issues_jwt_and_session(auth_client):
    r = _login(auth_client)
    assert r.status_code == 200, r.text
    body = r.json()
    claims = jwt.decode(body["access_token"], AUTH_SETTINGS.jwt_secret, algorithms=["HS256"],
                        issuer="ratemon-auth")
    assert claims["sub"] == str(user_id("rate_manager")) and claims["role"] == "RATE_MANAGER"
    assert claims["sid"] == body["session_id"] and claims["exp"] - claims["iat"] == AUTH_SETTINGS.access_token_ttl
    redis = auth_client.app.state.auth.store.r
    assert redis.hget(f"session:{claims['sid']}", "user_id") == claims["sub"]
    assert 0 < redis.ttl(f"session:{claims['sid']}") <= AUTH_SETTINGS.session_ttl
    me = auth_client.get("/auth/me", headers=_bearer(body["access_token"]))
    assert me.status_code == 200 and me.json()["user"]["login"] == "rate_manager"


def test_wrong_password_and_lockout(auth_client):
    for _ in range(AUTH_SETTINGS.max_failed_logins):
        r = _login(auth_client, "analyst", "wrong-password")
        assert r.status_code == 401 and r.json()["message"] == "Неверный логин или пароль"
    r = _login(auth_client, "analyst")
    assert r.status_code == 429 and r.json()["code"] == "TOO_MANY_REQUESTS"
    assert _login(auth_client, "nobody", "x").status_code == 401


def test_blocked_user_cannot_login(auth_client):
    r = _login(auth_client, "rate_manager_old")
    assert r.status_code == 403 and r.json()["message"] == "Учетная запись заблокирована"


def test_valid_jwt_without_session_is_rejected(auth_client):
    token = _login(auth_client).json()["access_token"]
    assert auth_client.post("/auth/logout", headers=_bearer(token)).status_code == 204
    r = auth_client.get("/auth/me", headers=_bearer(token))
    assert r.status_code == 401 and "Сессия завершена" in r.json()["message"]
    token = _login(auth_client).json()["access_token"]
    sid = jwt.decode(token, options={"verify_signature": False})["sid"]
    auth_client.app.state.auth.store.r.delete(f"session:{sid}")
    r = auth_client.post("/internal/introspect", json={"token": token}, headers=INTERNAL)
    assert r.json() == {"active": False, "code": "UNAUTHENTICATED",
                        "reason": "Сессия завершена или истекла: выполните вход заново"}


def test_tampered_and_expired_tokens():
    app = make_auth_app()
    c = TestClient(app, base_url="http://auth")
    token = _login(c).json()["access_token"]
    head, payload, signature = token.split(".")
    forged = f"{head}.{payload}.{signature[:-4]}AAAA"
    assert c.get("/auth/me", headers=_bearer(forged)).json()["message"] == "Недействительный токен доступа"
    expired, _ = tokens.issue(replace(AUTH_SETTINGS, access_token_ttl=-10), str(user_id("analyst")), "analyst",
                              "ANALYST", "sid-x")
    assert "Срок действия токена истек" in c.get("/auth/me", headers=_bearer(expired)).json()["message"]
    other_key, _ = tokens.issue(replace(AUTH_SETTINGS, jwt_secret="another-secret-0123456789abcdef01"),
                                str(user_id("admin")), "admin", "ADMIN", "sid-y")
    assert c.get("/auth/me", headers=_bearer(other_key)).status_code == 401


def test_register_requires_admin(auth_client):
    manager = _login(auth_client).json()["access_token"]
    admin = _login(auth_client, "admin").json()["access_token"]
    new_user = {"login": "k.novik", "password": "Novik2026", "full_name": "Новик Карина Сергеевна",
                "email": "k.novik@bank.example", "role": "RATE_MANAGER", "department": "Казначейство"}
    r = auth_client.post("/auth/register", json=new_user, headers=_bearer(manager))
    assert r.status_code == 403 and r.json()["required_roles"] == ["ADMIN"]
    r = auth_client.post("/auth/register", json=new_user, headers=_bearer(admin))
    assert r.status_code == 201 and r.json()["role"] == "RATE_MANAGER"
    assert auth_client.post("/auth/register", json=new_user, headers=_bearer(admin)).status_code == 409
    weak = {**new_user, "login": "weak.user", "email": "weak@bank.example", "password": "12345678"}
    r = auth_client.post("/auth/register", json=weak, headers=_bearer(admin))
    assert r.status_code == 400 and r.json()["field"] == "password"
    assert _login(auth_client, "k.novik", "Novik2026").status_code == 200
    stored = auth_client.app.state.auth.list_users()
    assert all("password" not in u for u in stored)


def test_block_user_revokes_sessions(auth_client):
    analyst = _login(auth_client, "analyst").json()["access_token"]
    admin = _login(auth_client, "admin").json()["access_token"]
    r = auth_client.patch(f"/auth/users/{user_id('analyst')}/status", json={"is_active": False},
                          headers=_bearer(admin))
    assert r.status_code == 200 and r.json()["is_active"] is False
    r = auth_client.post("/internal/introspect", json={"token": analyst}, headers=INTERNAL)
    assert r.json()["active"] is False
    assert _login(auth_client, "analyst").status_code == 403


def test_sessions_and_internal_access(auth_client):
    t1 = _login(auth_client).json()["access_token"]
    _login(auth_client)
    sessions = auth_client.get("/auth/sessions", headers=_bearer(t1)).json()
    assert len(sessions) == 2 and sum(s["current"] for s in sessions) == 1
    analyst = _login(auth_client, "analyst").json()["access_token"]
    r = auth_client.get("/auth/sessions", params={"user_id": str(user_id("rate_manager"))},
                        headers=_bearer(analyst))
    assert r.status_code == 403
    other = [s for s in sessions if not s["current"]][0]["session_id"]
    assert auth_client.delete(f"/auth/sessions/{other}", headers=_bearer(analyst)).status_code == 403
    assert auth_client.delete(f"/auth/sessions/{other}", headers=_bearer(t1)).status_code == 204
    assert auth_client.get("/internal/users").status_code == 401
    r = auth_client.get("/internal/users", params={"role": "ALCO_MEMBER", "only_active": True}, headers=INTERNAL)
    assert sorted(u["login"] for u in r.json()) == ["alco_chair", "alco_member"]


@pytest.mark.parametrize("path", ["/auth/me", "/auth/sessions", "/auth/roles"])
def test_user_endpoints_require_token(auth_client, path):
    r = auth_client.get(path)
    assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer"
