import logging
from uuid import uuid4
from contextlib import asynccontextmanager
from typing import Callable, Optional

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from strawberry.fastapi import GraphQLRouter

from app.bootstrap import Container
from app.config import load_settings
from app.gateway.schema import schema
from app.shared.tracing import operation_id

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def default_container() -> Container:
    return Container(load_settings(), network=True)


async def get_context(request: Request) -> dict:
    return {"clients": request.app.state.container.gateway_clients(), "request": request}


def create_app(container_factory: Optional[Callable[[], Container]] = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.container = (container_factory or default_container)()
        yield

    app = FastAPI(title="Мониторинг процентной политики банка – GraphQL API", lifespan=lifespan)
    app.include_router(GraphQLRouter(schema, context_getter=get_context), prefix="/graphql")

    @app.middleware("http")
    async def trace_request(request: Request, call_next):
        request_id = uuid4().hex
        token = operation_id.set(request_id)
        try:
            response = await call_next(request)
            response.headers["X-Request-ID"] = request_id
            return response
        finally:
            operation_id.reset(token)

    @app.get("/", include_in_schema=False)
    def root():
        return RedirectResponse("/graphql")

    @app.get("/events")
    def events(request: Request, limit: int = 20):
        events = request.app.state.container.events
        limit = max(0, min(limit, 200))
        return events.recent(limit) if hasattr(events, "recent") else list(events.journal)[:limit]

    @app.get("/health")
    def health(request: Request):
        container = request.app.state.container
        return {"status": "ok", "databases": [db.name for db in container.dbs.values()],
                "auth_service": container.settings.auth_url,
                "unavailable_stubs": sorted(container.unavailable)}

    return app


app = create_app()
