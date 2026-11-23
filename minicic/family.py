"""Synthetic family scenarios, not a demographic forecast or legal registry."""
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from datetime import date, timedelta
import math
import random
import re

from faker import Faker
from minicic import legacy_data
from minicic.demography import sample_lifetime
from minicic.normalization import normalize_name

DEFAULT_REFERENCE_DATE = date(2026, 1, 1)
TABLE_COLUMNS = {key: set(value) for key,value in legacy_data.TABLE_COLUMNS.items()}
TABLE_COLUMNS['pessoas'].add('nome_nascimento')
TABLE_COLUMNS['filiacoes'] = {'filho_id','responsavel_id','natureza','papel','data_inicio','ato_id'}
TABLE_KEYS = dict(legacy_data.TABLE_KEYS, filiacoes=('filho_id','responsavel_id','natureza'))
DATE_FIELDS = legacy_data.DATE_FIELDS | {'data_inicio'}


@dataclass(frozen=True)
class FamilyRules:
    union_min_age: int = 18
    union_max_age: int = 75
    max_partner_gap: int = 15
    mother_min_age: int = 18
    mother_max_age: int = 45
    father_min_age: int = 18
    father_max_age: int = 65
    sibling_spacing_days: int = 300
    children_weights: tuple = (.30,.50,.20)
    marriage_fraction: float = .70
    adoption_fraction: float = .05
    adoption_min_days: int = 30
    adoption_max_age: int = 18
    adopter_min_age: int = 18
    adopter_child_gap: int = 18
    generation_targets: tuple = (.40,.35,.25)

    def __post_init__(self):
        integer_fields = [name for name,value in asdict(self).items() if name not in
                          ('children_weights','marriage_fraction','adoption_fraction','generation_targets')]
        if any(type(getattr(self,name)) is not int or getattr(self,name)<1 for name in integer_fields):
            raise ValueError('Limites etários e intervalos devem ser inteiros positivos.')
        if any(getattr(self,a)>getattr(self,b) for a,b in
               [('union_min_age','union_max_age'),('mother_min_age','mother_max_age'),('father_min_age','father_max_age')]):
            raise ValueError('Faixa etária invertida.')
        for weights in [self.children_weights,self.generation_targets]:
            if len(weights)!=3 or any(not isinstance(w,(int,float)) or not math.isfinite(w) or w<0 for w in weights) or abs(sum(weights)-1)>1e-9:
                raise ValueError('Pesos devem conter três probabilidades somando um.')
        if not 0 <= self.marriage_fraction <= 1 or not 0 <= self.adoption_fraction <= 1:
            raise ValueError('Proporção fora de [0,1].')


def rules_from(value=None):
    return value if isinstance(value,FamilyRules) else FamilyRules(**(value or {}))


def anniversary(day, years):
    try:
        return day.replace(year=day.year+years)
    except ValueError:
        return day.replace(year=day.year+years, day=28)


def age_on(birthday, day):
    return day.year-birthday.year-((day.month,day.day)<(birthday.month,birthday.day))


def surname(name):
    return name.split()[-1]


def inherited_suffix(parents):
    return ' '.join(dict.fromkeys(surname(p['nome']) for p in parents))


def generate_family(size=1000, seed=42, reference_date=DEFAULT_REFERENCE_DATE, rules=None):
    legacy_data._check_parameters(size,seed,reference_date)
    if not 120 <= reference_date.year <= 9800:
        raise ValueError('Ano de referência familiar fora de 120..9800.')
    cfg=rules_from(rules);rng=random.Random(seed);fake=Faker('pt_BR');fake.seed_instance(seed)
    data={name:[] for name in TABLE_COLUMNS}
    for i in range(min(10,size)):
        data['serventias'].append({'id':f'SYN-SERVENTIA-{i+1:06d}','nome':f'Serventia Fictícia {i+1:02d}'})
    internal={};parents=defaultdict(set);links=[];unions=[]

    def ancestors(pid):
        return parents[pid] | {a for p in parents[pid] for a in parents[p]}

    def related(a,b):
        aa=ancestors(a);bb=ancestors(b)
        return a==b or a in bb or b in aa or bool(aa & bb)

    def add_person(birthday, sex, generation, genitors=()):
        pid=f'SYN-PESSOA-{len(data["pessoas"])+1:06d}'
        first=fake.first_name_female() if sex=='F' else fake.first_name_male()
        suffix=inherited_suffix([internal[p]['row'] for p in genitors]) if genitors else fake.last_name().split()[-1]
        name=first+' '+suffix
        # Two unrelated directed homonyms remain useful in demonstrations.
        if len(data['pessoas'])<2 and not genitors:
            first='José';name='José da Silva'
        row={'id':pid,'nome':name,'nome_nascimento':name,'nome_normalizado':normalize_name(name),'data_nascimento':birthday.isoformat()}
        lifetime=sample_lifetime(rng);whole=int(lifetime)
        start=anniversary(birthday,whole);end=anniversary(birthday,whole+1)
        death=start+timedelta(days=int((lifetime-whole)*(end-start).days))
        internal[pid]={'row':row,'birthday':birthday,'death':death,'sex':sex,'generation':generation,'first':first}
        data['pessoas'].append(row)
        for parent,role in zip(genitors,['genitora','genitor']):
            parents[pid].add(parent)
            links.append((pid,parent,'biologica',role,birthday))
        return pid

    root_count=max(1,int(size*cfg.generation_targets[0]))
    start=date(reference_date.year-105,1,1);end=date(reference_date.year-75,1,1)
    roots=[]
    for i in range(root_count):
        sex='M' if i<2 or i%2 else 'F'
        roots.append(add_person(start+timedelta(days=rng.randrange((end-start).days+1)),sex,0))

    def couple_generation(group):
        females=[p for p in group if internal[p]['sex']=='F']
        males=[p for p in group if internal[p]['sex']=='M']
        rng.shuffle(females);rng.shuffle(males);result=[]
        for mother in females:
            a=internal[mother]
            for j,father in enumerate(males):
                b=internal[father]
                if abs((a['birthday']-b['birthday']).days)>cfg.max_partner_gap*365.2425 or related(mother,father):
                    continue
                lower=max(anniversary(a['birthday'],cfg.union_min_age),anniversary(b['birthday'],cfg.union_min_age))
                upper=min(anniversary(a['birthday'],cfg.union_max_age+1)-timedelta(days=1),
                          anniversary(b['birthday'],cfg.union_max_age+1)-timedelta(days=1),a['death']-timedelta(days=1),b['death']-timedelta(days=1),reference_date)
                if lower>upper:continue
                day=lower+timedelta(days=rng.randint(0,min(5*365,(upper-lower).days)))
                kind='casamento' if rng.random()<cfg.marriage_fraction else 'uniao_estavel'
                unions.append((kind,day,mother,father));result.append((mother,father,day));males.pop(j);break
        return result

    def children(couples, target, generation):
        output=[]
        for mother,father,union_day in couples:
            a=internal[mother];b=internal[father]
            lower=max(union_day+timedelta(days=1),anniversary(a['birthday'],cfg.mother_min_age),anniversary(b['birthday'],cfg.father_min_age))
            upper=min(anniversary(a['birthday'],cfg.mother_max_age+1)-timedelta(days=1),
                      anniversary(b['birthday'],cfg.father_max_age+1)-timedelta(days=1),a['death']-timedelta(days=1),b['death']-timedelta(days=1),reference_date)
            if lower>upper:continue
            desired=anniversary(a['birthday'],max(cfg.mother_min_age,min(cfg.mother_max_age,round(rng.gauss(28,6)))))+timedelta(days=rng.randrange(365))
            day=min(upper,max(lower,desired))
            for _ in range(rng.choices([1,2,3],weights=cfg.children_weights,k=1)[0]):
                if len(output)>=target or len(data['pessoas'])>=size or day>upper:break
                output.append(add_person(day,rng.choice(['F','M']),generation,(mother,father)))
                day+=timedelta(days=rng.randint(cfg.sibling_spacing_days,max(cfg.sibling_spacing_days,4*365)))
        return output

    first=children(couple_generation(roots),int(size*cfg.generation_targets[1]),1)
    second=children(couple_generation(first),int(size*cfg.generation_targets[2]),2)
    # Never discard an early death or alter it to achieve the generation targets.
    while len(data['pessoas'])<size:
        day=date(reference_date.year-75,1,1)+timedelta(days=rng.randrange((reference_date-date(reference_date.year-75,1,1)).days+1))
        add_person(day,rng.choice(['F','M']),0)

    minors=[p for p in second if age_on(internal[p]['birthday'],reference_date)<cfg.adoption_max_age]
    rng.shuffle(minors)
    target=math.ceil(len(minors)*cfg.adoption_fraction)
    adopted=0
    for child in minors if target else []:
        c=internal[child]
        eligible=list(unions);rng.shuffle(eligible)
        eligible.sort(key=lambda u: -(internal[u[2]]['generation']+internal[u[3]]['generation']))
        for _,union_day,pa,pb in eligible:
            a=internal[pa];b=internal[pb]
            if related(child,pa) or related(child,pb):continue
            if any(anniversary(internal[p]['birthday'],cfg.adopter_child_gap)>c['birthday'] for p in [pa,pb]):continue
            lower=max(c['birthday']+timedelta(days=cfg.adoption_min_days),union_day,
                      anniversary(a['birthday'],cfg.adopter_min_age),anniversary(b['birthday'],cfg.adopter_min_age))
            upper=min(anniversary(c['birthday'],cfg.adoption_max_age)-timedelta(days=1),reference_date,
                      a['death']-timedelta(days=1),b['death']-timedelta(days=1),c['death']-timedelta(days=1))
            if lower>upper:continue
            day=lower+timedelta(days=rng.randint(0,(upper-lower).days))
            for p,role in [(pa,'adotante1'),(pb,'adotante2')]:
                parents[child].add(p);links.append((child,p,'adotiva',role,day))
            name=c['first']+' '+inherited_suffix([a['row'],b['row']])
            c['row']['nome']=name;c['row']['nome_normalizado']=normalize_name(name)
            adopted+=1;break
        if adopted>=target:break

    births={}
    def act(kind,day,participants):
        n=len(data['atos'])+1;aid=f'SYN-ATO-{n:06d}'
        data['atos'].append({'id':aid,'tipo':kind,'data_registro':day.isoformat(),'serventia_id':f'SYN-SERVENTIA-{(n-1)%len(data["serventias"])+1:06d}'})
        data['participacoes'].extend({'ato_id':aid,'pessoa_id':p,'papel':role} for p,role in participants)
        event(aid,'registro_criado',day,f'Criação sintética de registro de {kind}.')
        return aid

    def event(aid,kind,day,description):
        data['eventos'].append({'id':f'SYN-EVENTO-{len(data["eventos"])+1:06d}','ato_id':aid,'tipo':kind,'data_evento':day.isoformat(),'descricao':description})

    bio=defaultdict(list);adopt=defaultdict(list)
    for child,parent,nature,role,day in links:
        (bio if nature=='biologica' else adopt)[child].append((parent,role,day))
    for p in data['pessoas']:
        pid=p['id'];births[pid]=act('nascimento',internal[pid]['birthday'],[(pid,'registrado')]+[(a,b) for a,b,_ in bio[pid]])
    for kind,day,a,b in unions:
        role='conjuge' if kind=='casamento' else 'companheiro'
        act(kind,day,[(a,role),(b,role)])
    for pid,p in internal.items():
        if p['death']<=reference_date:act('obito',p['death'],[(pid,'falecido')])
    for child,parent,nature,role,day in links:
        data['filiacoes'].append({'filho_id':child,'responsavel_id':parent,'natureza':nature,'papel':role,'data_inicio':day.isoformat(),'ato_id':births[child]})
    for child,items in adopt.items():event(births[child],'adocao_registrada',items[0][2],'Filiação adotiva exclusivamente sintética.')
    validate_family(data,reference_date,cfg)
    if size>=1000 and (not second or not adopted or len({u[0] for u in unions})<2):
        raise ValueError('Configuração não produziu três gerações, adoção e ambos os tipos de união.')
    return canonical_family(data)


def canonical_family(data):
    return {name:sorted((dict(row) for row in data[name]),key=lambda row:tuple(row[k] for k in TABLE_KEYS[name])) for name in sorted(TABLE_COLUMNS)}


def validate_family(data,reference_date=DEFAULT_REFERENCE_DATE,rules=None):
    cfg=rules_from(rules)
    if not isinstance(data,dict) or set(data)!=set(TABLE_COLUMNS):raise ValueError('Tabelas familiares inválidas.')
    for name,columns in TABLE_COLUMNS.items():
        if not isinstance(data[name],list):raise ValueError('Tabela deve ser lista.')
        keys=set()
        for row in data[name]:
            if not isinstance(row,dict) or set(row)!=columns or any(not isinstance(v,str) or not v.strip() for v in row.values()):raise ValueError('Campos familiares inválidos: '+name)
            key=tuple(row[k] for k in TABLE_KEYS[name])
            if key in keys:raise ValueError('Identificador duplicado: '+name)
            keys.add(key)
            for field in columns & DATE_FIELDS:
                day=legacy_data._domain_date(row[field])
                if day>reference_date:raise ValueError('Data posterior à referência.')
    people={p['id']:p for p in data['pessoas']};acts={a['id']:a for a in data['atos']};offices={s['id'] for s in data['serventias']}
    if not people or not offices:raise ValueError('População vazia.')
    for name,prefix in [('pessoas','PESSOA'),('atos','ATO'),('serventias','SERVENTIA'),('eventos','EVENTO')]:
        if any(not re.fullmatch(rf'SYN-{prefix}-[0-9]{{6,}}',r['id']) for r in data[name]):raise ValueError('Identificador não sintético.')
    for p in people.values():
        if p['nome_normalizado']!=normalize_name(p['nome']):raise ValueError('Nome normalizado divergente.')
        if re.match(r'^(Dr\.|Dra\.|Sr\.|Sra\.|Srta\.)\s',p['nome']):raise ValueError('Título no nome familiar.')
    dates={pid:date.fromisoformat(p['data_nascimento']) for pid,p in people.items()}
    members=defaultdict(list)
    for p in data['participacoes']:
        if p['ato_id'] not in acts or p['pessoa_id'] not in people:raise ValueError('Participação sem referência.')
        members[p['ato_id']].append(p)
    births={};deaths={};unions=[];used=set()
    for aid,a in acts.items():
        if a['serventia_id'] not in offices:raise ValueError('Serventia inexistente.')
        ms=members[aid];day=date.fromisoformat(a['data_registro']);kind=a['tipo']
        if kind=='nascimento':
            registered=[p['pessoa_id'] for p in ms if p['papel']=='registrado']
            if len(registered)!=1 or registered[0] in births:raise ValueError('Nascimento duplicado ou sem registrado.')
            pid=registered[0]
            if day!=dates[pid]:raise ValueError('Nascimento divergente.')
            births[pid]=aid
        elif kind=='obito':
            if len(ms)!=1 or ms[0]['papel']!='falecido':raise ValueError('Óbito sem falecido.')
            pid=ms[0]['pessoa_id']
            if pid in deaths or day<dates[pid]:raise ValueError('Óbito inválido.')
            deaths[pid]=day
        elif kind in ('casamento','uniao_estavel'):
            role='conjuge' if kind=='casamento' else 'companheiro'
            if len(ms)!=2 or any(m['papel']!=role for m in ms):raise ValueError('Participantes da união inválidos.')
            ids=[m['pessoa_id'] for m in ms]
            if any(p in used for p in ids):raise ValueError('Uniões múltiplas fora do recorte.')
            used.update(ids)
            if any(not cfg.union_min_age<=age_on(dates[p],day)<=cfg.union_max_age for p in ids):raise ValueError('Idade de união inválida.')
            if abs((dates[ids[0]]-dates[ids[1]]).days)>cfg.max_partner_gap*365.2425:raise ValueError('Diferença etária da união inválida.')
            unions.append((ids,day))
        else:raise ValueError('Tipo de ato inválido.')
    if set(births)!=set(people):raise ValueError('Cada pessoa deve ter um nascimento.')
    if any(p in deaths and day>=deaths[p] for ids,day in unions for p in ids):raise ValueError('União após óbito.')
    grouped=defaultdict(list);graph=defaultdict(set)
    for f in data['filiacoes']:
        child=f['filho_id'];parent=f['responsavel_id'];nature=f['natureza'];day=date.fromisoformat(f['data_inicio'])
        if child not in people or parent not in people or child==parent or f['ato_id']!=births[child]:raise ValueError('Filiação sem referência ou autofiliação.')
        if nature not in ('biologica','adotiva'):raise ValueError('Natureza de filiação inválida.')
        if day<dates[child] or parent in deaths and day>=deaths[parent] or child in deaths and (day>deaths[child] or nature=='adotiva' and day==deaths[child]):raise ValueError('Filiação fora da vida dos participantes.')
        grouped[child,nature].append(f);graph[child].add(parent)
        if nature=='biologica':
            bounds=(cfg.mother_min_age,cfg.mother_max_age) if f['papel']=='genitora' else (cfg.father_min_age,cfg.father_max_age)
            if f['papel'] not in ('genitora','genitor') or day!=dates[child] or not bounds[0]<=age_on(dates[parent],day)<=bounds[1]:raise ValueError('Idade ou papel biológico inválido.')
        else:
            if f['papel'] not in ('adotante1','adotante2') or not cfg.adoption_min_days<=(day-dates[child]).days or age_on(dates[child],day)>=cfg.adoption_max_age:raise ValueError('Data ou papel adotivo inválido.')
            if age_on(dates[parent],day)<cfg.adopter_min_age or anniversary(dates[parent],cfg.adopter_child_gap)>dates[child]:raise ValueError('Idade adotiva inválida.')
    cache={};visiting=set()
    def ancestry(pid):
        if pid in visiting:raise ValueError('Ciclo de filiação.')
        if pid in cache:return cache[pid]
        visiting.add(pid);all_anc=set();depth=0
        for parent in graph[pid]:
            pa,pd=ancestry(parent);all_anc|=pa|{parent};depth=max(depth,pd+1)
        visiting.remove(pid)
        if depth>2:raise ValueError('Mais de três gerações.')
        cache[pid]=(all_anc,depth);return cache[pid]
    for pid in people:ancestry(pid)
    for ids,_ in unions:
        a,b=ids;aa=cache[a][0];bb=cache[b][0]
        if a in bb or b in aa or aa & bb:raise ValueError('União entre parentes conhecidos.')
    mothers=defaultdict(list)
    for pid,p in people.items():
        bi=grouped[pid,'biologica'];ad=grouped[pid,'adotiva']
        for nature,items,roles in [('biologica',bi,{'genitora','genitor'}),('adotiva',ad,{'adotante1','adotante2'})]:
            if items and (len(items)>2 or len({f['papel'] for f in items})!=len(items) or not {f['papel'] for f in items}<=roles or len({f['data_inicio'] for f in items})!=1):raise ValueError('Par de filiação inválido.')
        if {f['responsavel_id'] for f in bi}&{f['responsavel_id'] for f in ad}:raise ValueError('Genitor também adotante.')
        if bi:
            bi=sorted(bi,key=lambda f:f['papel']!='genitora')
            if not p['nome_nascimento'].endswith(' '+inherited_suffix([people[f['responsavel_id']] for f in bi])):raise ValueError('Sobrenome biológico incoerente.')
            for f in bi:
                if f['papel']=='genitora':mothers[f['responsavel_id']].append(dates[pid])
        if ad:
            ad=sorted(ad,key=lambda f:f['papel'])
            if not p['nome'].endswith(' '+inherited_suffix([people[f['responsavel_id']] for f in ad])):raise ValueError('Sobrenome adotivo incoerente.')
        elif p['nome']!=p['nome_nascimento']:raise ValueError('Nome alterado sem adoção.')
        expected={(pid,'registrado')}|{(f['responsavel_id'],f['papel']) for f in bi}
        if {(m['pessoa_id'],m['papel']) for m in members[births[pid]]}!=expected:raise ValueError('Filiação diverge das participações de nascimento.')
    for days in mothers.values():
        days.sort()
        if any((b-a).days<cfg.sibling_spacing_days for a,b in zip(days,days[1:])):raise ValueError('Intervalo entre irmãos inválido.')
    created=Counter();adoption_events=Counter()
    for event in data['eventos']:
        aid=event['ato_id'];day=date.fromisoformat(event['data_evento'])
        if aid not in acts:raise ValueError('Evento sem ato.')
        if event['tipo']=='registro_criado':
            if day!=date.fromisoformat(acts[aid]['data_registro']):raise ValueError('Evento de criação divergente.')
            created[aid]+=1
        elif event['tipo']=='adocao_registrada':
            child=next((p for p,a in births.items() if a==aid),None)
            links=grouped[child,'adotiva']
            if not links or any(f['data_inicio']!=day.isoformat() for f in links):raise ValueError('Evento adotivo divergente.')
            adoption_events[child]+=1
        else:raise ValueError('Tipo de evento inválido.')
    if any(created[aid]!=1 for aid in acts) or any(adoption_events[p]!=(1 if grouped[p,'adotiva'] else 0) for p in people):raise ValueError('Quantidade de eventos inválida.')


def population_statistics(data):
    parents=defaultdict(list)
    for f in data['filiacoes']:
        if f['natureza']=='biologica':parents[f['filho_id']].append(f['responsavel_id'])
    depths={}
    def depth(p):
        if p not in depths:depths[p]=max((depth(a)+1 for a in parents[p]),default=0)
        return depths[p]
    return {'generation_counts':dict(sorted(Counter(str(depth(p['id'])) for p in data['pessoas']).items())),
            'generation_target_fractions':list(FamilyRules().generation_targets),
            'adopted_people':len({f['filho_id'] for f in data['filiacoes'] if f['natureza']=='adotiva'}),
            'act_counts':dict(sorted(Counter(a['tipo'] for a in data['atos']).items())),
            'structural_violations':0}
