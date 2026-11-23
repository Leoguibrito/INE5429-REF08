"""Contratos de resposta públicos do recorte implementado."""

from datetime import date, datetime
from typing import Generic, Literal, TypeVar

from pydantic import BaseModel


T = TypeVar("T")
TipoAto = Literal["nascimento", "casamento", "obito", "uniao_estavel"]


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


class NomeCorrespondente(BaseModel):
    campo: Literal['atual', 'nascimento']
    nome: str
    similaridade: float | None = None


class PessoaBusca(BaseModel):
    pessoa_id: str
    nome: str
    ato_ids: list[str]
    similaridade: float | None = None
    correspondencias: list[NomeCorrespondente] | None = None


class ErrorResponse(BaseModel):
    error: str
    request_id: str


class PessoaFamilia(BaseModel):
    pessoa_id: str
    nome: str
    nome_nascimento: str
    data_nascimento: date


class FiliacaoResposta(BaseModel):
    filho_id: str
    responsavel_id: str
    natureza: Literal["biologica", "adotiva"]
    papel: str
    data_inicio: date
    ato_id: str


class FamiliaResposta(BaseModel):
    pessoa_id: str
    profundidade: Literal[2] = 2
    pessoas: list[PessoaFamilia]
    vinculos: list[FiliacaoResposta]


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"


class AuditoriaResposta(BaseModel):
    id: str
    horario: datetime
    ator_id: str
    operacao: str
    status: int
    duracao_ms: float
    request_id: str
    trace_id: str
