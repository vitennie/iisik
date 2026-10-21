import logging
import re
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Optional, Sequence

from auth_service import tokens
from auth_service.config import AuthSettings
from auth_service.db import AuthDatabase
from auth_service.errors import AuthError, bad_request, conflict, forbidden, not_found, unauthenticated
from auth_service.models import User
from auth_service.passwords import hash_password, policy_error, verify_password
from auth_service.repository import AuthRepository
from auth_service.sessions import SessionInfo, SessionStore

log = logging.getLogger("auth.service")

ADMIN = "ADMIN"
LOGIN_RE = re.compile(r"^[a-z0-9._-]{3,50}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def user_view(u: User) -> dict:
    return {"id": str(u.id), "login": u.login, "full_name": u.full_name, "email": u.email, "role": u.role,
            "department": u.department, "is_active": u.is_active}


def session_view(s: SessionInfo, current_sid: Optional[str] = None) -> dict:
    d = asdict(s)
    d["current"] = s.session_id == current_sid
    return d


@dataclass(frozen=True)
class Principal:
    user_id: str
    login: str
    role: str
    full_name: str
    session_id: str


class AuthService:
    def __init__(self, db: AuthDatabase, store: SessionStore, settings: AuthSettings):
        self.db = db
        self.store = store
        self.settings = settings
        self._dummy_hash = hash_password("dummy-password-1", settings.password_iterations)

    def login(self, login: str, password: str, ip: str = "", user_agent: str = "") -> dict:
        login = (login or "").strip().lower()
        if not login or not password:
            raise bad_request("Укажите логин и пароль")
        if self.store.failed_attempts(login) >= self.settings.max_failed_logins:
            minutes = max(1, self.store.lockout_left(login) // 60)
            raise AuthError(429, "TOO_MANY_REQUESTS",
                            f"Слишком много неудачных попыток входа. Повторите через {minutes} мин.")
        with self.db.session() as s:
            user = AuthRepository(s).by_login(login)
            valid = verify_password(password, user.password_hash if user else self._dummy_hash)
            if user is None or not valid:
                attempts = self.store.register_failure(login, self.settings.lockout_seconds)
                log.warning("Неудачный вход: %s (попытка %s)", login, attempts)
                raise unauthenticated("Неверный логин или пароль")
            if not user.is_active:
                raise forbidden("Учетная запись заблокирована")
            user.last_login_at = datetime.now(timezone.utc)
            view = user_view(user)
        self.store.reset_failures(login)
        session = self.store.create(view["id"], view["login"], view["role"], ip, user_agent)
        token, expires = tokens.issue(self.settings, view["id"], view["login"], view["role"], session.session_id)
        log.info("Вход пользователя %s, сессия %s", login, session.session_id[:8])
        return {"access_token": token, "token_type": "Bearer", "expires_at": expires.isoformat(),
                "expires_in": self.settings.access_token_ttl, "session_id": session.session_id,
                "session_ttl": session.ttl, "user": view}

    def logout(self, token: str) -> None:
        principal = self.authenticate(token, touch=False)
        self.store.delete(principal.session_id)
        log.info("Выход пользователя %s, сессия %s", principal.login, principal.session_id[:8])

    def authenticate(self, token: str, touch: bool = True) -> Principal:
        if not token:
            raise unauthenticated("Не передан токен доступа")
        try:
            claims = tokens.decode(self.settings, token)
        except tokens.TokenError as exc:
            raise unauthenticated(str(exc))
        session = self.store.get(claims["sid"])
        if session is None or session.user_id != claims["sub"]:
            raise unauthenticated("Сессия завершена или истекла: выполните вход заново")
        with self.db.session() as s:
            user = AuthRepository(s).get(uuid.UUID(claims["sub"]))
            if user is None or not user.is_active:
                self.store.delete(session.session_id)
                raise forbidden("Учетная запись заблокирована")
            principal = Principal(user_id=str(user.id), login=user.login, role=user.role,
                                  full_name=user.full_name, session_id=session.session_id)
        if touch:
            self.store.touch(session.session_id)
        return principal

    def introspect(self, token: str) -> dict:
        try:
            principal = self.authenticate(token)
        except AuthError as exc:
            return {"active": False, "code": exc.code, "reason": exc.message}
        session = self.store.get(principal.session_id)
        return {"active": True, "user": self.get_user(uuid.UUID(principal.user_id)),
                "session": session_view(session, principal.session_id) if session else None}

    def register(self, actor: Principal, login: str, password: str, full_name: str, email: str, role: str,
                 department: Optional[str] = None) -> dict:
        if actor.role != ADMIN:
            raise forbidden("Регистрировать пользователей может только администратор",
                            required_roles=[ADMIN], actual_role=actor.role)
        login = (login or "").strip().lower()
        email = (email or "").strip().lower()
        full_name = " ".join((full_name or "").split())
        if not LOGIN_RE.match(login):
            raise bad_request("Логин: 3–50 символов – латинские буквы, цифры, точка, дефис, подчеркивание",
                              "login")
        if len(full_name) < 5:
            raise bad_request("Укажите ФИО полностью", "fullName")
        if not EMAIL_RE.match(email):
            raise bad_request("Некорректный адрес электронной почты", "email")
        error = policy_error(password or "")
        if error:
            raise bad_request(error, "password")
        with self.db.session() as s:
            repo = AuthRepository(s)
            if repo.role(role) is None:
                raise bad_request(f"Неизвестная роль {role}", "role")
            if repo.by_login(login):
                raise conflict(f"Пользователь с логином {login} уже существует", "login")
            if repo.by_email(email):
                raise conflict(f"Пользователь с адресом {email} уже существует", "email")
            user = User(id=uuid.uuid4(), login=login,
                        password_hash=hash_password(password, self.settings.password_iterations),
                        full_name=full_name, email=email, role=role, department=department or None,
                        is_active=True, created_at=datetime.now(timezone.utc))
            repo.add(user)
            s.flush()
            log.info("Зарегистрирован пользователь %s (%s) администратором %s", login, role, actor.login)
            return user_view(user)

    def set_active(self, actor: Principal, user_id: uuid.UUID, active: bool) -> dict:
        if actor.role != ADMIN:
            raise forbidden("Блокировать пользователей может только администратор",
                            required_roles=[ADMIN], actual_role=actor.role)
        if str(user_id) == actor.user_id and not active:
            raise conflict("Нельзя заблокировать собственную учетную запись")
        with self.db.session() as s:
            user = AuthRepository(s).get(user_id)
            if user is None:
                raise not_found(f"Пользователь не найден: {user_id}")
            user.is_active = active
            view = user_view(user)
        if not active:
            closed = self.store.delete_all_for_user(str(user_id))
            log.info("Пользователь %s заблокирован, завершено сессий: %s", view["login"], closed)
        return view

    def get_user(self, user_id: uuid.UUID) -> dict:
        with self.db.session() as s:
            user = AuthRepository(s).get(user_id)
            if user is None:
                raise not_found(f"Пользователь не найден: {user_id}")
            return user_view(user)

    def users_by_ids(self, ids: Sequence[uuid.UUID]) -> list[dict]:
        with self.db.session() as s:
            return [user_view(u) for u in AuthRepository(s).get_many(ids)]

    def list_users(self, role: Optional[str] = None, only_active: bool = False) -> list[dict]:
        with self.db.session() as s:
            return [user_view(u) for u in AuthRepository(s).list_users(role, only_active)]

    def roles(self) -> list[dict]:
        with self.db.session() as s:
            return [{"code": r.code, "name": r.name, "description": r.description} for r in AuthRepository(s).roles()]

    def list_sessions(self, actor: Principal, user_id: Optional[str] = None) -> list[dict]:
        target = user_id or actor.user_id
        if target != actor.user_id and actor.role != ADMIN:
            raise forbidden("Просматривать сессии других пользователей может только администратор",
                            required_roles=[ADMIN], actual_role=actor.role)
        return [session_view(x, actor.session_id) for x in self.store.list_for_user(target)]

    def revoke_session(self, actor: Principal, session_id: str) -> None:
        session = self.store.get(session_id)
        if session is None:
            raise not_found("Сессия не найдена или уже завершена")
        if session.user_id != actor.user_id and actor.role != ADMIN:
            raise forbidden("Завершить чужую сессию может только администратор",
                            required_roles=[ADMIN], actual_role=actor.role)
        self.store.delete(session_id)
