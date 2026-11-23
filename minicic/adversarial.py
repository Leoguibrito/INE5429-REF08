"""Frozen, deterministic synthetic challenge sets; no threshold fitting."""
from collections import Counter, defaultdict
import random
from minicic.normalization import normalize_name

STRATA = ('nomes_curtos','transposicao_inicio','transposicao_meio','transposicao_fim',
          'erros_combinados','sobrenome_omitido','abreviacao','homonimos_proximos')


def transpose_first(name, location):
    first = name.split()[0]
    positions = [i for i in range(len(first)-1) if first[i]!=first[i+1]]
    if not positions:raise ValueError('Prenome sem transposição distinta.')
    desired = {'inicio':0,'meio':(len(first)-1)//2,'fim':len(first)-2}[location]
    index = min(positions,key=lambda p:(abs(p-desired),p))
    return name[:index]+name[index+1]+name[index]+name[index+2:]


def make_queries(dataset, seed=2206, per_stratum=20):
    if type(per_stratum) is not int or per_stratum<1:raise ValueError('Tamanho por estrato inválido.')
    rng=random.Random(seed)
    people=sorted(dataset['pessoas'],key=lambda p:p['id'])
    names={p['nome_normalizado'] for p in people}
    names.update(normalize_name(p.get('nome_nascimento') or p['nome']) for p in people)
    collisions=Counter(p['nome_normalizado'] for p in people)
    by_name=defaultdict(list);by_context=defaultdict(dict)
    for p in people:
        first,_,context=p['nome_normalizado'].partition(' ')
        by_name[p['nome_normalizado']].append(p)
        by_context[context].setdefault(first,p)
    pool=people.copy();rng.shuffle(pool);used=set();positives=[]
    for kind in STRATA:
        selected=[]
        for person in pool:
            name=person['nome_normalizado'];words=name.split()
            if person['id'] in used or len(words)<2 or len(words[0])<3:continue
            if kind=='nomes_curtos' and len(name)>12:continue
            if kind=='erros_combinados' and len(words)<3:continue
            neighbor=None
            if kind=='homonimos_proximos':
                if len(selected)%2==0:
                    neighbor=next((p for p in by_name[name] if p['id']!=person['id']),None)
                else:
                    first=words[0];context=' '.join(words[1:]);variants=set()
                    for pos in range(len(first)+1):
                        variants.update(first[:pos]+c+first[pos:] for c in 'abcdefghijklmnopqrstuvwxyz')
                        if pos<len(first):
                            variants.add(first[:pos]+first[pos+1:])
                            variants.update(first[:pos]+c+first[pos+1:] for c in 'abcdefghijklmnopqrstuvwxyz')
                    variants.discard(first)
                    neighbor=next((by_context[context][v] for v in sorted(variants) if v in by_context[context]),None)
                if neighbor is None:continue
            if kind=='sobrenome_omitido':term=' '.join(words[:-1])
            elif kind=='abreviacao':term=words[0][0]+'. '+' '.join(words[1:])
            elif kind=='erros_combinados':term=transpose_first(' '.join(words[:-1]),'inicio')
            elif kind=='homonimos_proximos':term=name
            else:term=transpose_first(name,kind.removeprefix('transposicao_') if kind.startswith('transposicao_') else 'inicio')
            if normalize_name(term)==name and kind!='homonimos_proximos':continue
            if not 3<=len(normalize_name(term))<=120:continue
            selected.append({'target':person['id'],'original':person['nome'],'term':term,'stratum':kind,
                'normalization_only':normalize_name(term)==name,'exact_homonyms':collisions[name]})
            if neighbor:
                selected[-1]['controlled_neighbor']={'id':neighbor['id'],'nome':neighbor['nome'],
                    'kind':'homonimo' if neighbor['nome_normalizado']==name else 'nome_proximo'}
            used.add(person['id'])
            if len(selected)==per_stratum:break
        if len(selected)<per_stratum:raise ValueError('População insuficiente para o estrato '+kind)
        positives.extend(selected)
    # These negatives have plausible name structure and no exact name in the corpus.
    # Returning candidates is reported separately, never interpreted as identity error.
    negatives=[];negative_names=set()
    for kind in ('vizinho_ausente','abreviado_ausente','recombinado_ausente'):
        selected=[]
        for i,p in enumerate(pool):
            words=p['nome_normalizado'].split()
            if kind=='vizinho_ausente':term=p['nome_normalizado'][:-1]+rng.choice('aeiou')
            elif kind=='abreviado_ausente':term=words[0]+' '+words[-1][0]+'.'
            else:term=words[0]+' '+pool[(i+1)%len(pool)]['nome_normalizado'].split()[-1]
            norm=normalize_name(term)
            if norm in names or norm in negative_names or len(norm)<3:continue
            negative_names.add(norm);selected.append({'term':term,'stratum':kind,'target':None})
            if len(selected)==per_stratum:break
        if len(selected)<per_stratum:raise ValueError('Negativas insuficientes: '+kind)
        negatives.extend(selected)
    return {'seed':seed,'per_stratum':per_stratum,'positives':positives,'negatives':negatives,
            'scope':'Synthetic retrieval challenges, not representative population or identity decisions.'}
