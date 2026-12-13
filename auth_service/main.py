import hmac
import logging
import uuid
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import Depends, FastAPI, Header, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from redis import Redis, RedisError

from auth_service.config import AuthSettings, load_settings
from auth_service.db import AuthDatabase
from auth_service.errors import AuthError, unauthenticated
from auth_service.seed import seed
from auth_service.service import AuthService, Principal
from auth_service.sessions import SessionStore

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def build_service(settings: AuthSettings, redis_client=None) -> AuthService:
    db = AuthDatabase(settings.database_url)
    db.create_schema()
    if settings.seed_on_startup:
        seed(db, settings.password_iterations)
    if redis_client is None:
        redis_client = Redis.from_url(settings.redis_url, decode_responses=True,
                                      socket_connect_timeout=1, socket_timeout=1)
    return AuthService(db, SessionStore(redis_client, settings.session_ttl), settings)


class LoginRequest(BaseModel):
    login: str = Field(examples=["rate_manager"])
    password: str = Field(examples=["Demo2026!"])
    client_ip: Optional[str] = Field(default=None, description="Адрес клиента (передает шлюз)")
    user_agent: Optional[str] = None


class IntrospectRequest(BaseModel):
    token: str


class RegisterRequest(BaseModel):
    login: str
    password: str
    full_name: str
    email: str
    role: str = Field(examples=["RATE_MANAGER"])
    department: Optional[str] = None


class StatusRequest(BaseModel):
    is_active: bool


class BatchRequest(BaseModel):
    ids: list[uuid.UUID]


def auth(request: Request) -> AuthService:
    return request.app.state.auth


def bearer_token(authorization: Optional[str] = Header(default=None)) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise unauthenticated("Не передан токен доступа (заголовок Authorization: Bearer <JWT>)")
    return authorization[7:].strip()


def current_user(token: str = Depends(bearer_token), service: AuthService = Depends(auth)) -> Principal:
    return service.authenticate(token)


def internal_call(x_service_token: Optional[str] = Header(default=None),
                  service: AuthService = Depends(auth)) -> None:
    if not x_service_token or not hmac.compare_digest(x_service_token, service.settings.service_token):
        raise AuthError(401, "UNAUTHENTICATED", "Неверный служебный токен")


def create_app(service: Optional[AuthService] = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if app.state.auth is None:
            app.state.auth = build_service(load_settings())
        yield

    app = FastAPI(title="ratemon auth-service", version="1.0",
                  description="Аутентификация, JWT, сессии в Redis, пользователи и роли", lifespan=lifespan)
    app.state.auth = service

    @app.exception_handler(AuthError)
    async def auth_error(request: Request, exc: AuthError):
        headers = {"WWW-Authenticate": "Bearer"} if exc.status == 401 else None
        return JSONResponse(status_code=exc.status, headers=headers,
                            content={"code": exc.code, "message": exc.message, **exc.details})

    @app.exception_handler(RedisError)
    async def session_store_error(request: Request, exc: RedisError):
        logging.getLogger("ratemon.auth").warning("session store unavailable error=%s", type(exc).__name__)
        return JSONResponse(status_code=503, content={"code": "SERVICE_UNAVAILABLE",
                                                     "message": "Хранилище сессий недоступно"})

    @app.post("/auth/login", tags=["auth"], summary="Вход: проверка пароля, создание сессии, выдача JWT")
    def login(body: LoginRequest, request: Request, service: AuthService = Depends(auth)):
        ip = body.client_ip or (request.client.host if request.client else "")
        ua = body.user_agent or request.headers.get("user-agent", "")
        return service.login(body.login, body.password, ip, ua)

    @app.post("/auth/logout", tags=["auth"], status_code=204, summary="Выход: удаление сессии из Redis")
    def logout(token: str = Depends(bearer_token), service: AuthService = Depends(auth)):
        service.logout(token)
        return Response(status_code=204)

    @app.get("/auth/me", tags=["auth"], summary="Текущий пользователь и сессия")
    def me(token: str = Depends(bearer_token), service: AuthService = Depends(auth)):
        result = service.introspect(token)
        if not result["active"]:
            raise AuthError(403 if result["code"] == "FORBIDDEN" else 401, result["code"], result["reason"])
        return result

    @app.post("/auth/register", tags=["users"], status_code=201, summary="Регистрация пользователя (ADMIN)")
    def register(body: RegisterRequest, actor: Principal = Depends(current_user),
                 service: AuthService = Depends(auth)):
        return service.register(actor, body.login, body.password, body.full_name, body.email, body.role,
                                body.department)

    @app.patch("/auth/users/{user_id}/status", tags=["users"], summary="Блокировка / разблокировка (ADMIN)")
    def set_status(user_id: uuid.UUID, body: StatusRequest, actor: Principal = Depends(current_user),
                   service: AuthService = Depends(auth)):
        return service.set_active(actor, user_id, body.is_active)

    @app.get("/auth/roles", tags=["users"], summary="Справочник ролей")
    def roles(actor: Principal = Depends(current_user), service: AuthService = Depends(auth)):
        return service.roles()

    @app.get("/auth/sessions", tags=["sessions"], summary="Активные сессии (свои; ADMIN – любого пользователя)")
    def sessions(user_id: Optional[uuid.UUID] = None, actor: Principal = Depends(current_user),
                 service: AuthService = Depends(auth)):
        return service.list_sessions(actor, str(user_id) if user_id else None)

    @app.delete("/auth/sessions/{session_id}", tags=["sessions"], status_code=204, summary="Завершение сессии")
    def revoke(session_id: str, actor: Principal = Depends(current_user), service: AuthService = Depends(auth)):
        service.revoke_session(actor, session_id)
        return Response(status_code=204)

    @app.post("/internal/introspect", tags=["internal"], dependencies=[Depends(internal_call)],
              summary="Проверка JWT и сессии для шлюза")
    def introspect(body: IntrospectRequest, service: AuthService = Depends(auth)):
        return service.introspect(body.token)

    @app.get("/internal/users/{user_id}", tags=["internal"], dependencies=[Depends(internal_call)])
    def get_user(user_id: uuid.UUID, service: AuthService = Depends(auth)):
        return service.get_user(user_id)

    @app.post("/internal/users/batch", tags=["internal"], dependencies=[Depends(internal_call)])
    def users_batch(body: BatchRequest, service: AuthService = Depends(auth)):
        return service.users_by_ids(body.ids)

    @app.get("/internal/users", tags=["internal"], dependencies=[Depends(internal_call)])
    def list_users(role: Optional[str] = None, only_active: bool = False, service: AuthService = Depends(auth)):
        return service.list_users(role, only_active)

    @app.get("/health", tags=["internal"])
    def health(service: AuthService = Depends(auth)):
        service.store.r.ping()
        return {"status": "ok"}

    return app


app = create_app()
