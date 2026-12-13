from __future__ import annotations

import logging
import uuid
from datetime import datetime
from typing import Optional, Sequence

import httpx

from app.clients.dto import AuthenticatedDTO, AuthResultDTO, SessionDTO, UserDTO
from app.clients.interfaces import AuthClient, UserServiceClient
from app.shared.enums import UserRole
from app.shared.errors import (ForbiddenError, NotFoundError, PreconditionError, ServiceUnavailableError,
                               TooManyRequestsError, UnauthenticatedError, ValidationError)
from app.shared.tracing import operation_id

log = logging.getLogger("ratemon.auth-client")
SERVICE = "auth-service"


def user_dto(d: dict) -> UserDTO:
    return UserDTO(id=uuid.UUID(d["id"]), full_name=d["full_name"], email=d["email"], role=UserRole(d["role"]),
                   department=d.get("department"), is_active=d["is_active"], login=d.get("login"))


def session_dto(d: dict) -> SessionDTO:
    return SessionDTO(session_id=d["session_id"], user_id=uuid.UUID(d["user_id"]),
                      created_at=datetime.fromisoformat(d["created_at"]),
                      last_seen_at=datetime.fromisoformat(d["last_seen_at"]), expires_in=int(d["ttl"]),
                      ip=d.get("ip") or "", user_agent=d.get("user_agent") or "", current=bool(d.get("current")))


def _error(resp: httpx.Response) -> Exception:
    try:
        body = resp.json()
    except ValueError:
        body = {}
    if not isinstance(body, dict):
        body = {}
    message = body.get("message") or f"{SERVICE}: HTTP {resp.status_code}"
    details = {k: v for k, v in body.items() if k not in ("code", "message", "detail")}
    status = resp.status_code
    if status in (400, 422):
        return ValidationError(message, **details)
    if status == 401:
        return UnauthenticatedError(message)
    if status == 403:
        return ForbiddenError(message, **details)
    if status == 404:
        return NotFoundError("Объект", "", message=message)
    if status == 409:
        return PreconditionError(message, **details)
    if status == 429:
        return TooManyRequestsError(message)
    return ServiceUnavailableError(SERVICE, f"HTTP {status}")


class AuthServiceClient(AuthClient, UserServiceClient):
    def __init__(self, http: httpx.Client, service_token: str):
        self.http = http
        self.service_token = service_token

    def _request(self, method: str, url: str, *, token: Optional[str] = None, internal: bool = False,
                 **kwargs) -> httpx.Response:
        headers = {}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if internal:
            headers["X-Service-Token"] = self.service_token
        try:
            resp = self.http.request(method, url, headers=headers, **kwargs)
        except httpx.HTTPError as exc:
            log.warning("auth-service %s %s failed request_id=%s: %s", method, url, operation_id.get(), exc)
            raise ServiceUnavailableError(SERVICE, "нет соединения") from exc
        log.info("auth-service %s %s status=%s request_id=%s", method, url, resp.status_code, operation_id.get())
        if resp.status_code >= 400:
            raise _error(resp)
        return resp

    def get_user(self, user_id: uuid.UUID) -> UserDTO:
        return user_dto(self._request("GET", f"/internal/users/{user_id}", internal=True).json())

    def get_users_by_ids(self, ids: Sequence[uuid.UUID]) -> list[UserDTO]:
        resp = self._request("POST", "/internal/users/batch", internal=True, json={"ids": [str(i) for i in ids]})
        return [user_dto(d) for d in resp.json()]

    def list_users(self, role: Optional[UserRole] = None, only_active: bool = False) -> list[UserDTO]:
        params: dict[str, str] = {"only_active": str(only_active).lower()}
        if role:
            params["role"] = role.value
        return [user_dto(d) for d in self._request("GET", "/internal/users", internal=True, params=params).json()]

    def login(self, login: str, password: str, client_ip: str = "", user_agent: str = "") -> AuthResultDTO:
        d = self._request("POST", "/auth/login", json={"login": login, "password": password,
                                                         "client_ip": client_ip, "user_agent": user_agent}).json()
        return AuthResultDTO(access_token=d["access_token"], token_type=d["token_type"],
                             expires_at=datetime.fromisoformat(d["expires_at"]), session_id=d["session_id"],
                             session_ttl=int(d["session_ttl"]), user=user_dto(d["user"]))

    def logout(self, token: str) -> None:
        self._request("POST", "/auth/logout", token=token)

    def authenticate(self, token: str) -> AuthenticatedDTO:
        d = self._request("POST", "/internal/introspect", internal=True, json={"token": token}).json()
        if not d.get("active"):
            if d.get("code") == "FORBIDDEN":
                raise ForbiddenError(d.get("reason") or "Доступ запрещен")
            raise UnauthenticatedError(d.get("reason") or "Требуется вход в систему")
        return AuthenticatedDTO(user=user_dto(d["user"]), session=session_dto(d["session"]))

    def register(self, token: str, login: str, password: str, full_name: str, email: str, role: UserRole,
                 department: Optional[str] = None) -> UserDTO:
        body = {"login": login, "password": password, "full_name": full_name, "email": email,
                "role": role.value, "department": department}
        return user_dto(self._request("POST", "/auth/register", token=token, json=body).json())

    def set_user_active(self, token: str, user_id: uuid.UUID, active: bool) -> UserDTO:
        resp = self._request("PATCH", f"/auth/users/{user_id}/status", token=token, json={"is_active": active})
        return user_dto(resp.json())

    def list_sessions(self, token: str, user_id: Optional[uuid.UUID] = None) -> list[SessionDTO]:
        params = {"user_id": str(user_id)} if user_id else {}
        return [session_dto(d) for d in self._request("GET", "/auth/sessions", token=token, params=params).json()]

    def revoke_session(self, token: str, session_id: str) -> None:
        self._request("DELETE", f"/auth/sessions/{session_id}", token=token)
