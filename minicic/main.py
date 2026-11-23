"""Fábrica ASGI: uvicorn minicic.main:create_app --factory --no-access-log."""

from contextlib import asynccontextmanager
from uuid import uuid4
from time import perf_counter
from starlette.concurrency import run_in_threadpool
from minicic import audit
from minicic.limiter import RateLimiter
from minicic.telemetry import Telemetry

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException

from minicic.api import router, audit_router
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
        telemetry.shutdown()
        engine.dispose()

    app = FastAPI(
        title="Mini-CIC — população familiar",
        version="0.6.0",
        description="Laboratório local de registros sintéticos, busca textual e controles de acesso.",
        lifespan=lifespan,
    )
    app.state.engine = engine
    app.state.actors = actors
    app.state.settings = settings
    app.state.limiter = RateLimiter()
    telemetry = Telemetry(engine, settings.telemetry_dir, settings.instance)
    app.state.telemetry = telemetry

    @app.middleware("http")
    async def request_id_middleware(request: Request, call_next):
        # Generate our own ID; never echo untrusted header contents into evidence.
        request.state.request_id = str(uuid4())
        start = perf_counter()
        with telemetry.tracer.start_as_current_span("http.request", record_exception=False, set_status_on_exception=False) as span:
            try:
                response = await call_next(request)
            except Exception:
                response = error_response(request, 500, "erro_interno")
            route = request.scope.get("route")
            method = request.method if request.method in {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"} else "OTHER"
            operation = method + " " + getattr(route, "path", "/desconhecida")
            trace_id = f"{span.get_span_context().trace_id:032x}"
            if request.url.path.startswith("/api/v1/"):
                try:
                    await run_in_threadpool(audit.persist, engine,
                        actor_id=getattr(request.state, "actor_id", "desconhecido"),
                        operation=operation, status=response.status_code,
                        duration_ms=(perf_counter() - start) * 1000,
                        request_id=request.state.request_id, trace_id=trace_id)
                except Exception:
                    telemetry.failure("audit_persistence_failed", request.state.request_id)
                    if response.status_code < 400:
                        response = error_response(request, 503, "auditoria_indisponivel")
            span.set_attribute("http.route", operation)
            span.set_attribute("http.response.status_code", response.status_code)
            telemetry.record(operation, response.status_code, (perf_counter() - start) * 1000)
            response.headers["X-Request-ID"] = request.state.request_id
            response.headers["X-MiniCIC-Instance"] = settings.instance
            return response

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        codes = {
            401: "credencial_invalida",
            403: "acesso_negado",
            404: "nao_encontrado",
            405: "metodo_nao_permitido",
            422: "entrada_invalida",
            429: "limite_excedido",
            503: "servico_indisponivel",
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
            # Readiness covers the actual application contract, not only connectivity.
            ok = connection.execute(text("""
                SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname='pg_trgm')
                AND has_table_privilege(current_user, 'pessoas', 'SELECT')
                AND has_table_privilege(current_user, 'serventias', 'SELECT')
                AND has_table_privilege(current_user, 'atos', 'SELECT')
                AND has_table_privilege(current_user, 'participacoes', 'SELECT')
                AND has_table_privilege(current_user, 'eventos', 'SELECT')
                AND has_table_privilege(current_user, 'filiacoes', 'SELECT')
                AND has_table_privilege(current_user, 'auditoria', 'SELECT')
                AND has_table_privilege(current_user, 'auditoria', 'INSERT')
            """)).scalar_one()
            # Explicit column inventory also rejects a partially migrated schema.
            connection.execute(text("SELECT filho_id, responsavel_id, natureza, papel, data_inicio, ato_id FROM filiacoes LIMIT 0"))
            connection.execute(text("SELECT nome_nascimento, nome_nascimento_normalizado FROM pessoas LIMIT 0"))
            connection.execute(text("SELECT id, horario, ator_id, operacao, status, duracao_ms, request_id, trace_id FROM auditoria LIMIT 0"))
            connection.execute(text("""SELECT pessoas.id, pessoas.nome, pessoas.nome_normalizado,
                pessoas.data_nascimento, serventias.id, serventias.nome, atos.id, atos.tipo,
                atos.data_registro, atos.serventia_id, participacoes.ato_id,
                participacoes.pessoa_id, participacoes.papel, eventos.id, eventos.ato_id,
                eventos.tipo, eventos.data_evento, eventos.descricao
                FROM pessoas, serventias, atos, participacoes, eventos LIMIT 0"""))
            if not ok:
                raise HTTPException(503, "servico_indisponivel")
        return HealthResponse()

    app.include_router(router)
    app.include_router(audit_router)
    return app
