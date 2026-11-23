"""Candidate retrieval shared by the API and the offline experimental diagnosis.

Scores describe text proximity. They are never identity probabilities.
"""
from dataclasses import dataclass
from typing import Literal
from sqlalchemy import REAL, cast, func, literal, select, text, union_all
from sqlalchemy.orm import Session
from minicic.models import Pessoa
from minicic.normalization import normalize_name

NameField = Literal['atual', 'nascimento', 'todos']
Mode = Literal['exata', 'aproximada']
FIELDS = {'atual': Pessoa.nome_normalizado, 'nascimento': Pessoa.nome_nascimento_normalizado}


def selected_fields(field: NameField):
    if field not in ('atual', 'nascimento', 'todos'):
        raise ValueError('Campo de nome inválido.')
    return tuple(FIELDS) if field == 'todos' else (field,)


def configure(session: Session, threshold: float):
    session.execute(text("SELECT set_config('pg_trgm.similarity_threshold', :t, true)"), {'t': str(threshold)})


def candidate_query(term: str, mode: Mode, field: NameField, threshold: float):
    """One row per person BEFORE ordering/pagination, using the best eligible name."""
    if mode not in ('exata', 'aproximada'):
        raise ValueError('Modo inválido.')
    queries = []
    for kind in selected_fields(field):
        column = FIELDS[kind]
        score = func.similarity(column, term) if mode == 'aproximada' else cast(1, REAL)
        predicate = (column.bool_op('%')(term) & (score >= cast(threshold, REAL))) if mode == 'aproximada' else column == term
        queries.append(select(Pessoa.id.label('pessoa_id'), score.label('score')).where(predicate))
    if len(queries) == 1:
        return queries[0]
    names = union_all(*queries).subquery()
    return select(names.c.pessoa_id, func.max(names.c.score).label('score')).group_by(names.c.pessoa_id)


@dataclass
class SearchHit:
    person: Pessoa
    score: float
    matches: list[dict]


def search(session: Session, term: str, mode: Mode, field: NameField, threshold: float, limit=20, offset=0):
    if mode == 'aproximada':
        configure(session, threshold)
    candidates = candidate_query(term, mode, field, threshold).subquery()
    order = (candidates.c.score.desc(), Pessoa.id) if mode == 'aproximada' else (Pessoa.id,)
    rows = session.execute(select(Pessoa, candidates.c.score).join(candidates, Pessoa.id == candidates.c.pessoa_id)
                           .order_by(*order).limit(limit).offset(offset)).all()
    details = {}
    # Default responses retain their original shape. Explicit historical/all-name
    # searches explain every matching name, without merging distinct people.
    if rows and field != 'atual':
        ids = [p.id for p, _ in rows]
        for kind in selected_fields(field):
            column = FIELDS[kind]
            value = Pessoa.nome if kind == 'atual' else func.coalesce(Pessoa.nome_nascimento, Pessoa.nome)
            score = func.similarity(column, term) if mode == 'aproximada' else cast(1, REAL)
            predicate = (column.bool_op('%')(term) & (score >= cast(threshold, REAL))) if mode == 'aproximada' else column == term
            for pid, original, number in session.execute(select(Pessoa.id, value, score).where(Pessoa.id.in_(ids), predicate)):
                details.setdefault(pid, []).append({'campo': kind, 'nome': original,
                    'similaridade': number if mode == 'aproximada' else None})
    return [SearchHit(p, score, details.get(p.id, [])) for p, score in rows]
