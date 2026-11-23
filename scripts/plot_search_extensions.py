#!/usr/bin/env python3
"""Offline charts from measured evidence. Install requirements-analysis.txt."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.ticker import MaxNLocator

COLORS=['#12322e','#c79a6b','#d16f59','#507d9b','#777777']
LABELS={'nomes_curtos':'Nomes curtos + transposição','transposicao_inicio':'Transposição no início',
    'transposicao_meio':'Transposição no meio','transposicao_fim':'Transposição no fim',
    'erros_combinados':'Transposição + sobrenome omitido','sobrenome_omitido':'Sobrenome omitido',
    'abreviacao':'Prenome abreviado','homonimos_proximos':'Homônimos e nomes próximos'}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--run',type=Path,required=True);a=p.parse_args()
    run=a.run;output=run/'graficos';output.mkdir(exist_ok=False)
    quality=json.loads((run/'quality.json').read_text());benchmark=json.loads((run/'benchmark/benchmark.json').read_text())
    plt.rcParams.update({'font.size':11,'axes.spines.top':False,'axes.spines.right':False,'svg.fonttype':'none'})
    def save(fig,name):
        fig.savefig(output/(name+'.svg'),bbox_inches='tight')
        fig.savefig(output/(name+'.png'),dpi=180,bbox_inches='tight');plt.close(fig)
    rows=list(quality['by_stratum'].items())
    fig,ax=plt.subplots(figsize=(11,5.4),layout='constrained')
    scores=[v['Recall@5']*100 for _,v in rows]
    bars=ax.barh([LABELS[k] for k,_ in rows],scores,color=COLORS[0]);ax.invert_yaxis()
    ax.set(xlim=(0,115),xlabel='Alvos entre os cinco primeiros (%)',title='Casos adversos: recuperação varia com a perturbação')
    for bar,(_,v) in zip(bars,rows):ax.text(bar.get_width()+1,bar.get_y()+bar.get_height()/2,f"{round(v['Recall@5']*v['n'])}/{v['n']}",va='center')
    fig.supxlabel('20 positivos por grupo · familiar-v2, 10 mil pessoas · limiar 0,55 · sem ajuste pelo conjunto',fontsize=9)
    save(fig,'recuperacao-por-caso')
    fig,axes=plt.subplots(1,2,figsize=(11,4.5),layout='constrained')
    causes=quality['diagnoses'];labels={'abaixo_do_limiar':'Abaixo do limiar','no_top5':'No top-5','fora_top5':'Fora do top-5','fora_top20':'Fora do top-20'}
    keys=list(causes);axes[0].bar([labels[k] for k in keys],[causes[k] for k in keys],color=[COLORS[2] if k!='no_top5' else COLORS[0] for k in keys]);axes[0].tick_params(axis='x',labelrotation=15)
    axes[0].bar_label(axes[0].containers[0],padding=3)
    axes[0].set(title='Diagnóstico dos 160 positivos',ylabel='Consultas');axes[0].yaxis.set_major_locator(MaxNLocator(integer=True))
    n=quality['negatives'];axes[1].bar(['Com candidatos','Sem candidatos'],[n['with_candidates'],n['n']-n['with_candidates']],color=[COLORS[1],COLORS[3]])
    axes[1].bar_label(axes[1].containers[0],padding=3)
    axes[1].set(title='60 negativas plausíveis',ylabel='Consultas');axes[1].yaxis.set_major_locator(MaxNLocator(integer=True))
    fig.supxlabel('Retornar candidatos não significa identificar uma pessoa. Negativas fora dos denominadores de Recall/MRR.',fontsize=9)
    save(fig,'diagnostico-e-negativas')
    fig,ax=plt.subplots(figsize=(10,4.6),layout='constrained')
    for offset,(mode,label,color) in enumerate([('exata','Exata',COLORS[0]),('aproximada','Aproximada',COLORS[1])]):
        positions=[i+offset*.32 for i in range(3)]
        values=[benchmark['by_round'][f'round{i+1}'][mode]['p95_ms'] for i in range(3)]
        ax.bar(positions,values,width=.30,label=label,color=color)
        for x,value in zip(positions,values):ax.text(x,value,f'{value:.2f}'.replace('.',','),ha='center',va='bottom')
    ax.set_xticks([i+.16 for i in range(3)],['Rodada 1','Rodada 2','Rodada 3'])
    ax.set(ylabel='Latência HTTP p95 (ms)',title='Desempenho local da população familiar');ax.legend()
    ax.margins(y=.2)
    fig.supxlabel('10 mil pessoas · 5 req/s · 10 credenciais · 3 × 120 s · OpenTelemetry ativo · aquecimento excluído',fontsize=9)
    save(fig,'latencia-p95')
    samples=json.loads((run/'benchmark/resources.json').read_text())['samples']
    fig,axes=plt.subplots(2,1,figsize=(10,6),sharex=True,layout='constrained');start=samples[0]['time_ns']
    for group,color,label in [('api',COLORS[0],'API'),('postgresql',COLORS[1],'PostgreSQL')]:
        times=[];cpu=[];memory=[]
        for row in samples:
            records=[r for r in row['processes'] if r['group']==group]
            times.append((row['time_ns']-start)/1e9)
            cpu.append(sum(r['cpu_percent'] for r in records) if records and all(r['cpu_percent'] is not None for r in records) else float('nan'))
            memory.append(sum(r['rss_bytes'] for r in records)/1024**2 if records and all(r['rss_bytes'] is not None for r in records) else float('nan'))
        axes[0].plot(times,cpu,color=color,label=label);axes[1].plot(times,memory,color=color,label=label)
    axes[0].set(title='Recursos dos processos durante o benchmark',ylabel='CPU (% de um núcleo)');axes[0].legend()
    axes[1].set(ylabel='Soma RSS (MiB)',xlabel='Tempo desde o início (s)')
    fig.supxlabel('Inclui aquecimento. RSS soma processos e pode contar memória compartilhada mais de uma vez. Ausências não são zero.',fontsize=9)
    save(fig,'recursos')
    metadata={'script_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'matplotlib':matplotlib.__version__,'source_files':{str(p.relative_to(run)):hashlib.sha256(p.read_bytes()).hexdigest() for p in [run/'quality.json',run/'benchmark/benchmark.json',run/'benchmark/resources.json']},'figures':[p.name for p in output.glob('*.svg')]}
    (output/'fontes.json').write_text(json.dumps(metadata,indent=2)+'\n')
    print('Gráficos:',output)

if __name__=='__main__':main()
