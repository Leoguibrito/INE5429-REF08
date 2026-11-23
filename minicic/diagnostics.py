"""Offline, reference-target diagnosis. Never installed as an HTTP endpoint.

Only deterministic synthetic evaluation files may retain terms/target names.
Operational audit/log/trace streams must not include these diagnostics.
"""
from sqlalchemy import REAL, cast, func, or_, and_, select, case
from minicic.models import Pessoa
from minicic.normalization import normalize_name
from minicic.search import FIELDS, candidate_query, configure, selected_fields


def classify(rank, eligible, ties, target_exists=True):
    if not target_exists:
        return 'alvo_ausente_da_base'
    if not eligible:
        return 'abaixo_do_limiar'
    if rank > 20:
        return 'fora_top20'
    if rank > 5:
        return 'fora_top5'
    return 'no_top5'


def diagnose(session, term, target_id=None, *, threshold=.55, field='atual', mode='aproximada'):
    normalized = normalize_name(term)
    if not 3 <= len(normalized) <= 120:
        raise ValueError('Consulta diagnóstica inválida.')
    fields = selected_fields(field)
    if mode == 'aproximada':
        configure(session, threshold)
    q = candidate_query(normalized, mode, field, threshold).subquery()
    count = session.scalar(select(func.count()).select_from(q))
    top = session.execute(select(q).order_by(q.c.score.desc(), q.c.pessoa_id).limit(20)).mappings().all()
    effective = session.scalar(select(cast(threshold, REAL)))
    base = {'term': term, 'target': target_id, 'mode': mode, 'campo_nome': field,
            'threshold_configured': threshold, 'threshold_real': effective,
            'candidate_count': count, 'top20': [dict(r) for r in top],
            'top_score_ties': session.scalar(select(func.count()).select_from(q).where(q.c.score == top[0]['score'])) if top else 0,
            'top_two_margin': float(top[0]['score']-top[1]['score']) if len(top)>1 else None,
            'identity_decision': False}
    if target_id is None:
        return {**base, 'diagnosis': 'negativa_sem_alvo', 'rank': None, 'target_scores': None, 'target_ties': None}
    target = session.get(Pessoa, target_id)
    if target is None:
        return {**base, 'diagnosis': 'alvo_ausente_da_base', 'rank': None, 'target_scores': None, 'target_ties': None}
    values = session.execute(select(*(func.similarity(FIELDS[f], normalized) if mode=='aproximada'
                                     else case((FIELDS[f] == normalized, 1.0), else_=0.0) for f in fields)).where(Pessoa.id==target_id)).one()
    scores = dict(zip(fields, values))
    score = max((v for v in scores.values() if v is not None), default=0)
    eligible = score >= effective if mode=='aproximada' else score==1
    rank = None
    ties = 0
    if eligible:
        rank = 1 + session.scalar(select(func.count()).select_from(q).where(or_(q.c.score>cast(score,REAL),
            and_(q.c.score==cast(score,REAL),q.c.pessoa_id<target_id))))
        ties = session.scalar(select(func.count()).select_from(q).where(q.c.score==cast(score,REAL)))
    return {**base,'target_scores':scores,'target_score':score,'eligible':eligible,'rank':rank,
            'target_ties':ties,'has_target_tie':ties>1,'diagnosis':('sem_correspondencia_exata' if mode=='exata' and not eligible else classify(rank,eligible,ties)),
            'cutoff_top5':top[4]['score'] if len(top)>=5 else None}
