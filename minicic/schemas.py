"""Contratos de resposta públicos do recorte implementado."""

from datetime import date
from typing import Generic, Literal, TypeVar

from pydantic import BaseModel


T = TypeVar("T")
TipoAto = Literal["nascimento", "casamento", "obito"]


class Paginated(BaseModel, Generic[T]):
    items: list[T]
    limit: int
    offset: int


class AtoResumo(BaseModel):
    ato_id: str
    tipo: TipoAto
    data_registro: date
    serventia_id: str


class ParticipacaoResposta(BaseModel):
    pessoa_id: str
    papel: str
    nome: str


class AtoDetalhe(AtoResumo):
    participacoes: list[ParticipacaoResposta]


class EventoResposta(BaseModel):
    evento_id: str
    ato_id: str
    tipo: str
    data_evento: date
    descricao: str


class PessoaBusca(BaseModel):
    pessoa_id: str
    nome: str
    ato_ids: list[str]


class ErrorResponse(BaseModel):
    error: str
    request_id: str


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
