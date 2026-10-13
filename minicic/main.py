"""Fábrica ASGI: uvicorn minicic.main:create_app --factory --no-access-log."""

from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException

from minicic.api import router
from minicic.auth import load_actors
from minicic.config import Settings
from minicic.database import build_engine
from minicic.schemas import ErrorResponse, HealthResponse


def error_response(request: Request, status_code: int, error: str, headers=None) -> JSONResponse:
    request_id = getattr(request.state, "request_id", str(uuid4()))
    return JSONResponse(
        status_code=status_code,
        content={"error": error, "request_id": request_id},
        headers={**(headers or {}), "X-Request-ID": request_id},
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    actors = load_actors(settings.auth_file)
    engine = build_engine(settings.database_url)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        engine.dispose()

    app = FastAPI(
        title="Mini-CIC — Protótipo inicial",
        version="0.1.0",
        description=(
            "Consultas autenticadas a registros inteiramente sintéticos. "
            "Neste incremento, apenas busca exata; auditoria, limitação de frequência "
            "e busca aproximada permanecem planejadas."
        ),
        lifespan=lifespan,
    )
    app.state.engine = engine
    app.state.actors = actors
    app.state.settings = settings

    @app.middleware("http")
    async def request_id_middleware(request: Request, call_next):
        # Generate our own ID; never echo untrusted header contents into evidence.
        request.state.request_id = str(uuid4())
        try:
            response = await call_next(request)
        except Exception:
            # No exception text, request input, SQL or credential is serialized.
            response = error_response(request, 500, "erro_interno")
        response.headers["X-Request-ID"] = request.state.request_id
        return response

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        codes = {
            401: "credencial_invalida",
            403: "acesso_negado",
            404: "nao_encontrado",
            405: "metodo_nao_permitido",
            422: "entrada_invalida",
        }
        return error_response(
            request, exc.status_code, codes.get(exc.status_code, "erro_http"), exc.headers
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        # Pydantic's default detail includes the rejected input; omit it entirely.
        return error_response(request, 422, "entrada_invalida")

    @app.exception_handler(SQLAlchemyError)
    async def database_error(request: Request, exc: SQLAlchemyError):
        return error_response(request, 503, "servico_indisponivel")

    @app.get("/health/live", response_model=HealthResponse, tags=["Saúde"])
    def live() -> HealthResponse:
        return HealthResponse()

    @app.get(
        "/health/ready",
        response_model=HealthResponse,
        tags=["Saúde"],
        responses={503: {"model": ErrorResponse, "description": "Banco indisponível."}},
    )
    def ready() -> HealthResponse:
        with app.state.engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return HealthResponse()

    app.include_router(router)
    return app
