"""Consultas REST somente leitura, com ordenação e paginação determinísticas."""

from dataclasses import dataclass
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from minicic.auth import require_consulta
from minicic.database import get_session
from minicic.models import Ato, Evento, Participacao, Pessoa
from minicic.normalization import normalize_name
from minicic.schemas import (
    AtoDetalhe,
    AtoResumo,
    ErrorResponse,
    EventoResposta,
    Paginated,
    ParticipacaoResposta,
    PessoaBusca,
    TipoAto,
)


router = APIRouter(
    prefix="/api/v1",
    dependencies=[Depends(require_consulta)],
    responses={
        401: {"model": ErrorResponse, "description": "Credencial ausente ou inválida."},
        403: {"model": ErrorResponse, "description": "Papel de consulta ausente."},
        422: {"model": ErrorResponse, "description": "Entrada ou paginação inválida."},
        503: {"model": ErrorResponse, "description": "Banco temporariamente indisponível."},
    },
)

SessionDep = Annotated[Session, Depends(get_session)]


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


@router.get("/busca", response_model=Paginated[PessoaBusca], tags=["Busca"])
def buscar_pessoas(
    session: SessionDep,
    pagination: PaginationDep,
    termo: Annotated[str, Query(description="Nome; entre 3 e 120 caracteres após normalização.")],
    modo: Literal["exata"] = "exata",
) -> Paginated[PessoaBusca]:
    termo_normalizado = normalize_name(termo)
    if not 3 <= len(termo_normalizado) <= 120:
        raise HTTPException(422, "entrada_invalida")
    pessoas = session.scalars(
        select(Pessoa)
        .where(Pessoa.nome_normalizado == termo_normalizado)
        .order_by(Pessoa.id)
        .limit(pagination.limit)
        .offset(pagination.offset)
    ).all()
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
            )
            for pessoa in pessoas
        ],
        limit=pagination.limit,
        offset=pagination.offset,
    )
