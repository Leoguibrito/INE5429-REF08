"""Consultas REST somente leitura, com ordenação e paginação determinísticas."""

from dataclasses import dataclass
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import select, func, text, cast, REAL
from sqlalchemy.orm import Session

from minicic.auth import require_consulta, require_auditoria
from minicic.database import get_session
from minicic.models import Ato, Evento, Participacao, Pessoa, Auditoria, Filiacao
from minicic.normalization import normalize_name
from minicic.search import search, NameField
from minicic.schemas import (
    AuditoriaResposta,
    AtoDetalhe,
    AtoResumo,
    ErrorResponse,
    EventoResposta,
    Paginated,
    ParticipacaoResposta,
    PessoaBusca,
    TipoAto,
    FamiliaResposta, PessoaFamilia, FiliacaoResposta,
)


router = APIRouter(
    prefix="/api/v1",
    dependencies=[Depends(require_consulta)],
    responses={
        401: {"model": ErrorResponse, "description": "Credencial ausente ou inválida."},
        403: {"model": ErrorResponse, "description": "Papel requerido ausente."},
        422: {"model": ErrorResponse, "description": "Entrada ou paginação inválida."},
        429: {"model": ErrorResponse, "description": "Limite por credencial excedido."},
        503: {"model": ErrorResponse, "description": "Banco temporariamente indisponível."},
    },
)

SessionDep = Annotated[Session, Depends(get_session, scope="function")]


@dataclass(frozen=True)
class Pagination:
    limit: int
    offset: int


def get_pagination(
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Pagination:
    if offset + limit > 1000:
        raise HTTPException(422, "entrada_invalida")
    return Pagination(limit=limit, offset=offset)


PaginationDep = Annotated[Pagination, Depends(get_pagination)]


def ato_resumo(ato: Ato) -> AtoResumo:
    return AtoResumo(
        ato_id=ato.id,
        tipo=ato.tipo,
        data_registro=ato.data_registro,
        serventia_id=ato.serventia_id,
    )


@router.get("/atos", response_model=Paginated[AtoResumo], tags=["Atos"])
def listar_atos(
    session: SessionDep,
    pagination: PaginationDep,
    tipo: TipoAto | None = None,
    serventia_id: Annotated[str | None, Query(min_length=1, max_length=64)] = None,
) -> Paginated[AtoResumo]:
    query = select(Ato)
    if tipo is not None:
        query = query.where(Ato.tipo == tipo)
    if serventia_id is not None:
        query = query.where(Ato.serventia_id == serventia_id)
    atos = session.scalars(
        query.order_by(Ato.id).limit(pagination.limit).offset(pagination.offset)
    ).all()
    return Paginated(
        items=[ato_resumo(ato) for ato in atos],
        limit=pagination.limit,
        offset=pagination.offset,
    )


@router.get(
    "/atos/{ato_id}",
    response_model=AtoDetalhe,
    tags=["Atos"],
    responses={404: {"model": ErrorResponse, "description": "Ato inexistente."}},
)
def consultar_ato(ato_id: str, session: SessionDep) -> AtoDetalhe:
    ato = session.get(Ato, ato_id)
    if ato is None:
        raise HTTPException(404, "nao_encontrado")
    participacoes = session.execute(
        select(Participacao.pessoa_id, Participacao.papel, Pessoa.nome)
        .join(Pessoa, Pessoa.id == Participacao.pessoa_id)
        .where(Participacao.ato_id == ato_id)
        .order_by(Participacao.pessoa_id)
    ).all()
    return AtoDetalhe(
        **ato_resumo(ato).model_dump(),
        participacoes=[
            ParticipacaoResposta(pessoa_id=pessoa_id, papel=papel, nome=nome)
            for pessoa_id, papel, nome in participacoes
        ],
    )


@router.get(
    "/atos/{ato_id}/eventos",
    response_model=Paginated[EventoResposta],
    tags=["Eventos"],
    responses={404: {"model": ErrorResponse, "description": "Ato inexistente."}},
)
def listar_eventos(
    ato_id: str, session: SessionDep, pagination: PaginationDep
) -> Paginated[EventoResposta]:
    if session.get(Ato, ato_id) is None:
        raise HTTPException(404, "nao_encontrado")
    eventos = session.scalars(
        select(Evento)
        .where(Evento.ato_id == ato_id)
        .order_by(Evento.id)
        .limit(pagination.limit)
        .offset(pagination.offset)
    ).all()
    return Paginated(
        items=[
            EventoResposta(
                evento_id=evento.id,
                ato_id=evento.ato_id,
                tipo=evento.tipo,
                data_evento=evento.data_evento,
                descricao=evento.descricao,
            )
            for evento in eventos
        ],
        limit=pagination.limit,
        offset=pagination.offset,
    )


@router.get("/busca", response_model=Paginated[PessoaBusca], response_model_exclude_none=True, tags=["Busca"])
def buscar_pessoas(
    request: Request,
    session: SessionDep,
    pagination: PaginationDep,
    termo: Annotated[str, Query(description="Nome; entre 3 e 120 caracteres após normalização.")],
    modo: Literal["exata", "aproximada"] = "exata",
    campo_nome: NameField = "atual",
) -> Paginated[PessoaBusca]:
    termo_normalizado = normalize_name(termo)
    if not 3 <= len(termo_normalizado) <= 120:
        raise HTTPException(422, "entrada_invalida")
    hits = search(session, termo_normalizado, modo, campo_nome,
                  request.app.state.settings.similarity_threshold, pagination.limit, pagination.offset)
    pessoas = [hit.person for hit in hits]
    scores = {hit.person.id: hit.score for hit in hits}
    matches = {hit.person.id: hit.matches for hit in hits}
    atos_por_pessoa: dict[str, list[str]] = {pessoa.id: [] for pessoa in pessoas}
    if pessoas:
        participacoes = session.execute(
            select(Participacao.pessoa_id, Participacao.ato_id)
            .where(Participacao.pessoa_id.in_(atos_por_pessoa))
            .order_by(Participacao.pessoa_id, Participacao.ato_id)
        ).all()
        for pessoa_id, ato_id in participacoes:
            atos_por_pessoa[pessoa_id].append(ato_id)
    return Paginated(
        items=[
            PessoaBusca(
                pessoa_id=pessoa.id,
                nome=pessoa.nome,
                ato_ids=atos_por_pessoa[pessoa.id],
                similaridade=scores[pessoa.id] if modo == "aproximada" else None,
                correspondencias=matches[pessoa.id] if campo_nome != "atual" else None,
            )
            for pessoa in pessoas
        ],
        limit=pagination.limit,
        offset=pagination.offset,
    )


@router.get("/pessoas/{pessoa_id}/familia", response_model=FamiliaResposta, tags=["Famílias"],
            responses={404: {"model": ErrorResponse, "description": "Pessoa inexistente."}})
def consultar_familia(pessoa_id: str, session: SessionDep) -> FamiliaResposta:
    if session.get(Pessoa, pessoa_id) is None:
        raise HTTPException(404, "nao_encontrado")
    ids = {pessoa_id}
    frontier = {pessoa_id}
    links = []
    for _ in range(2):
        if not frontier:
            break
        rows = session.scalars(select(Filiacao).where(Filiacao.filho_id.in_(frontier))
                   .order_by(Filiacao.filho_id, Filiacao.natureza, Filiacao.papel, Filiacao.responsavel_id)).all()
        links.extend(rows)
        next_ids = {row.responsavel_id for row in rows}
        frontier = next_ids - ids
        ids.update(next_ids)
    if len(ids) > 21:
        raise HTTPException(503, "dominio_inconsistente")
    people = session.scalars(select(Pessoa).where(Pessoa.id.in_(ids)).order_by(Pessoa.id)).all()
    return FamiliaResposta(pessoa_id=pessoa_id,
        pessoas=[PessoaFamilia(pessoa_id=p.id, nome=p.nome, nome_nascimento=p.nome_nascimento or p.nome,
                               data_nascimento=p.data_nascimento) for p in people],
        vinculos=[FiliacaoResposta(**{field: getattr(row, field) for field in FiliacaoResposta.model_fields}) for row in links])


audit_router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_auditoria)],
    responses=router.responses)

@audit_router.get("/auditoria", response_model=Paginated[AuditoriaResposta], tags=["Auditoria"])
def listar_auditoria(session: SessionDep, pagination: PaginationDep):
    records = session.scalars(select(Auditoria).order_by(Auditoria.horario.desc(), Auditoria.id)
        .limit(pagination.limit).offset(pagination.offset)).all()
    return Paginated(items=[AuditoriaResposta(**{field: getattr(row, field)
        for field in AuditoriaResposta.model_fields}) for row in records],
        limit=pagination.limit, offset=pagination.offset)
