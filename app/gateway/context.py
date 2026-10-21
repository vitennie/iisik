from typing import Optional

from strawberry.types import Info

from app.bootstrap import GatewayClients
from app.shared.errors import DomainError, UnauthenticatedError
from app.shared.security import Actor


def clients(info: Info) -> GatewayClients:
    return info.context["clients"]


def bearer_token(info: Info) -> Optional[str]:
    header = info.context["request"].headers.get("authorization", "")
    if header.lower().startswith("bearer ") and header[7:].strip():
        return header[7:].strip()
    return None


def _authenticate(info: Info) -> Actor:
    token = bearer_token(info)
    if token is None:
        raise UnauthenticatedError("Требуется вход в систему: передайте заголовок Authorization: Bearer <JWT>")
    result = clients(info).auth.authenticate(token)
    u = result.user
    return Actor(user_id=u.id, role=u.role, full_name=u.full_name, session_id=result.session.session_id)


def actor(info: Info) -> Actor:
    ctx = info.context
    if "actor" not in ctx:
        try:
            ctx["actor"] = _authenticate(info)
        except DomainError as exc:
            ctx["actor"] = exc
    result = ctx["actor"]
    if isinstance(result, DomainError):
        raise result
    return result
