import re
from datetime import date, timedelta
from pathlib import Path

from strawberry.permission import PermissionExtension

from app.services.rate_policy.seed import pid, prop_id
from tests.conftest import code, gql, login

ME = "{ me { login fullName role } }"


def test_query_requires_token(client):
    assert code(gql(client, "{ products { code } }")) == "UNAUTHENTICATED"
    assert code(gql(client, "{ products { code } }", token="not-a-jwt")) == "UNAUTHENTICATED"
    data = gql(client, "{ __schema { queryType { name } } }")
    assert data["data"]["__schema"]["queryType"]["name"] == "Query"


def test_login_me_and_sessions(fresh_client):
    data = gql(fresh_client, """mutation { login(input: {login: "rate_manager", password: "Demo2026!"}) {
        accessToken tokenType sessionTtl user { fullName role } } }""")
    payload = data["data"]["login"]
    assert payload["tokenType"] == "Bearer" and payload["user"]["role"] == "RATE_MANAGER"
    token = payload["accessToken"]
    me = gql(fresh_client, ME, token=token)["data"]["me"]
    assert me == {"login": "rate_manager", "fullName": "Мельник Ольга Викторовна", "role": "RATE_MANAGER"}
    sessions = gql(fresh_client, "{ activeSessions { current expiresIn user { login } } }", token=token)
    assert [s["current"] for s in sessions["data"]["activeSessions"]] == [True]


def test_wrong_password(fresh_client):
    data = gql(fresh_client, """mutation { login(input: {login: "analyst", password: "bad"}) { accessToken } }""")
    assert code(data) == "UNAUTHENTICATED" and data["errors"][0]["message"] == "Неверный логин или пароль"


def test_logout_makes_token_invalid(fresh_client):
    token = login(fresh_client, "analyst")
    assert gql(fresh_client, "mutation { logout }", token=token)["data"]["logout"] is True
    data = gql(fresh_client, ME, token=token)
    assert code(data) == "UNAUTHENTICATED" and "Сессия завершена" in data["errors"][0]["message"]


def test_role_protection(fresh_client):
    m = """mutation($i: CreateRateProposalInput!) { createRateProposal(input: $i) { id author { login } } }"""
    later = (date.today() + timedelta(days=40)).isoformat()
    inp = {"i": {"productId": str(pid("DEP_RET_BYN_6M")), "proposedRate": "10.75", "effectiveFrom": later,
                 "justification": "Выравнивание ставки со средним уровнем рынка"}}
    data = gql(fresh_client, m, inp, user="analyst")
    assert code(data) == "FORBIDDEN"
    assert data["errors"][0]["extensions"]["required_roles"] == ["RATE_MANAGER"]
    data = gql(fresh_client, m, inp, user="rate_manager")
    assert data["data"]["createRateProposal"]["author"]["login"] == "rate_manager"
    assert code(gql(fresh_client, "{ users { login } }", user="rate_manager")) == "FORBIDDEN"
    assert len(gql(fresh_client, "{ users { login } }", user="admin")["data"]["users"]) == 7


def test_drafts_visible_only_to_author(client):
    q = "{ rateProposals(filter: {status: DRAFT}) { id author { login } } }"
    own = gql(client, q, user="rate_manager")["data"]["rateProposals"]
    assert [p["id"] for p in own] == [str(prop_id("P4"))]
    assert gql(client, q, user="alco_chair")["data"]["rateProposals"] == []
    data = gql(client, '{ rateProposal(id: "%s") { status } }' % prop_id("P4"), user="alco_chair")
    assert code(data) == "NOT_FOUND"
    assert len(gql(client, q, user="admin")["data"]["rateProposals"]) == 1


def test_notifications_only_own(client):
    data = gql(client, "{ notifications { recipient { login } } }", user="alco_chair")
    assert {n["recipient"]["login"] for n in data["data"]["notifications"]} == {"alco_chair"}


def test_register_and_block_via_graphql(fresh_client):
    reg = """mutation($i: RegisterUserInput!) { registerUser(input: $i) { id login role isActive } }"""
    inp = {"i": {"login": "k.novik", "password": "Novik2026", "fullName": "Новик Карина Сергеевна",
                 "email": "k.novik@bank.example", "role": "RATE_MANAGER"}}
    assert code(gql(fresh_client, reg, inp, user="rate_manager")) == "FORBIDDEN"
    admin = login(fresh_client, "admin")
    user = gql(fresh_client, reg, inp, token=admin)["data"]["registerUser"]
    assert user["login"] == "k.novik" and user["isActive"] is True
    assert code(gql(fresh_client, reg, inp, token=admin)) == "FAILED_PRECONDITION"
    token = login(fresh_client, "k.novik", "Novik2026")
    drafts = gql(fresh_client, "{ rateProposals(filter: {status: DRAFT}) { id } }", token=token)
    assert drafts["data"]["rateProposals"] == []
    block = 'mutation { setUserActive(userId: "%s", isActive: false) { isActive } }' % user["id"]
    assert gql(fresh_client, block, token=admin)["data"]["setUserActive"]["isActive"] is False
    assert code(gql(fresh_client, ME, token=token)) in ("UNAUTHENTICATED", "FORBIDDEN")


def test_all_operations_are_protected():
    from app.gateway.mutations import Mutation
    from app.gateway.queries import Query
    unprotected = []
    for root in (Query, Mutation):
        for f in root.__strawberry_definition__.fields:
            protected = bool(getattr(f, "permission_classes", None)) or any(
                isinstance(e, PermissionExtension) for e in (f.extensions or []))
            if not protected and f.python_name != "login":
                unprotected.append(f"{root.__name__}.{f.python_name}")
    assert not unprotected, unprotected


def test_gateway_does_not_store_users_or_check_passwords():
    root = Path(__file__).resolve().parents[1] / "app"
    forbidden = re.compile(r"^\s*(import jwt|from jwt|import auth_service|from auth_service)|password_hash|pbkdf2",
                           re.MULTILINE)
    offenders = [str(p.relative_to(root)) for p in root.rglob("*.py") if forbidden.search(p.read_text("utf-8"))]
    assert offenders == []
