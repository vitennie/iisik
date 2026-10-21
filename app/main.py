import logging
from contextlib import asynccontextmanager
from typing import Callable, Optional

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from strawberry.fastapi import GraphQLRouter

from app.bootstrap import Container
from app.config import load_settings
from app.gateway.schema import schema

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def default_container() -> Container:
    settings = load_settings()
    container = Container(settings)
    container.init_schemas()
    if settings.seed_on_startup:
        container.seed()
    container.apply_unavailable_from_env()
    return container


async def get_context(request: Request) -> dict:
    return {"clients": request.app.state.container.gateway_clients(), "request": request}


def create_app(container_factory: Optional[Callable[[], Container]] = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.container = (container_factory or default_container)()
        yield

    app = FastAPI(title="Мониторинг процентной политики банка – GraphQL API", lifespan=lifespan)
    app.include_router(GraphQLRouter(schema, context_getter=get_context), prefix="/graphql")

    @app.get("/", include_in_schema=False)
    def root():
        return RedirectResponse("/graphql")

    @app.get("/events")
    def events(request: Request, limit: int = 20):
        return list(request.app.state.container.events.journal)[:limit]

    @app.get("/health")
    def health(request: Request):
        container = request.app.state.container
        return {"status": "ok", "databases": [db.name for db in container.dbs.values()],
                "auth_service": container.settings.auth_url,
                "unavailable_stubs": sorted(container.unavailable)}

    return app


app = create_app()
