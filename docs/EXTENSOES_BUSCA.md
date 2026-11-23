# Consultas adversas, diagnóstico e nomes de nascimento

O Mini-CIC é um ambiente experimental local com dados sintéticos. Esta evolução amplia a avaliação e o contrato de recuperação de candidatos; não transforma similaridade em identificação civil nem a população familiar em uma amostra representativa do Brasil.

## Busca por nome atual, de nascimento ou ambos

A operação continua sendo `GET /api/v1/busca`, com autenticação e papel `consulta`, auditoria antes da liberação, limite compartilhado e a paginação existente. Não foram acrescentadas operações HTTP. O novo parâmetro é:

| `campo_nome` | Comportamento |
|---|---|
| `atual` (padrão) | Consulta somente o nome atual. O JSON anterior permanece compatível. |
| `nascimento` | Consulta o nome de nascimento. Pessoas legadas sem esse campo usam seu nome atual como referência. |
| `todos` | Consulta ambos, reúne as correspondências por identificador e pagina depois da deduplicação. |

Funciona em `modo=exata` e `modo=aproximada`. A mesma normalização é aplicada à carga e à consulta. Em busca aproximada, a pontuação da pessoa é o maior score entre os nomes que atingiram o limiar; a ordenação continua sendo score decrescente e identificador crescente. No modo exato, a ordem é por identificador. O cliente não altera o limiar. A referência consolidada permanece **0,55**, sem novo ajuste pelos conjuntos adversos.

Nos modos `nascimento` e `todos`, cada pessoa recebe `correspondencias`, com `campo`, `nome` original e, na modalidade aproximada, `similaridade`. A chave `nome` principal continua mostrando o nome atual. Só são listados os nomes que efetivamente corresponderam. Uma pessoa com dois nomes correspondentes aparece uma vez; pessoas homônimas com IDs diferentes continuam separadas.

Exemplo do perfil familiar de mil pessoas, semente 42: pesquisar **Cecília Teixeira Fogaça** com `campo_nome=nascimento` encontra a pessoa **Cecília Araújo Ribeiro**, preservando `SYN-PESSOA-000774`. O nome anterior não é uma segunda pessoa. A presença de correspondências também não estabelece que uma consulta de um consumidor se refira àquela identidade.

```bash
make local-up PYTHON=.venv/bin/python INSTANCIA=demobusca PORTA=8051 LIMIAR=0.55
.venv/bin/python - <<'PY'
import json
from pathlib import Path
import httpx
credenciais=json.loads(Path('.secrets/demobusca/credentials.json').read_text())
resposta=httpx.get('http://127.0.0.1:8051/api/v1/busca',
    params={'termo':'Cecília Teixeira Fogaça','modo':'exata','campo_nome':'nascimento'},
    headers={'Authorization':'Bearer '+credenciais['consulta']},trust_env=False)
resposta.raise_for_status()
print(json.dumps(resposta.json(),ensure_ascii=False,indent=2))
PY
```

A migração aditiva `0004_birth_name_search` calcula `nome_nascimento_normalizado` com o normalizador existente e cria índices B-tree/GIN. A carga verifica a consistência desse campo derivado. O dado canônico e os hashes dos perfis `legado-v1` e `familiar-v2` não mudam: o novo índice não integra a representação canônica. A prontidão verifica a existência da coluna. Não há gravação pelo usuário da API; migração e carga são operações administrativas.

## Conjunto adverso determinístico

Semente **2206**, perfil familiar de dez mil pessoas, vinte positivos por grupo e **160 alvos distintos**:

| Grupo | Construção |
|---|---|
| Nomes curtos | Nome normalizado de até 12 caracteres, com transposição no prenome. |
| Transposição no início | Troca de letras adjacentes distintas perto do início do prenome. |
| Transposição no meio | Troca de letras adjacentes distintas perto do centro do prenome. |
| Transposição no fim | Troca de letras adjacentes distintas perto do fim do prenome. |
| Erros combinados | Transposição no prenome e omissão do último sobrenome. |
| Sobrenome omitido | Remoção do último componente do nome. |
| Abreviação | Prenome reduzido à inicial, mantendo os componentes seguintes. |
| Homônimos e nomes próximos | Dez casos com outra pessoa de nome igual e dez com um prenome diferente por uma edição e os demais componentes iguais. O distrator real é registrado. |

As posições são as mais próximas possíveis do ponto escolhido dentro do primeiro componente, sem trocar letras iguais. Podem coincidir em prenomes muito curtos. Esses grupos não são uma estimativa da frequência de erros em registros reais. Os alvos são distintos entre positivos; os distratores podem aparecer em outros casos. Não há ajuste do limiar com este conjunto.

Há **60 negativas**, vinte por grupo: variação de um nome ausente, abreviação ausente e recombinação de componentes de nomes. Todos têm estrutura de nome, e a geração verifica que o nome normalizado não existe em nenhum dos dois campos do corpus. Isso representa ausência de correspondência textual exata na população sintética. Não comprova ausência de uma pessoa no mundo real.

Negativas ficam fora dos denominadores de Recall@5 e MRR@20. O relatório informa separadamente quantas retornaram candidatos. Esse número não é uma taxa de identificação falsa: a API oferece candidatos e não decide identidade. Empates, quantidade de candidatos e margens entre os primeiros scores também são registrados.

## Diagnóstico por consulta

O diagnóstico é **offline**, destinado ao operador do experimento, com acesso explícito ao PostgreSQL e ao identificador-alvo conhecido. Não existe endpoint público que revele scores de pessoas excluídas do filtro. Termos e nomes só aparecem nos arquivos intencionais de avaliação sintética, nunca em logs, auditoria ou telemetria operacionais.

A recuperação de candidatos é compartilhada com a API. Para cada positivo, o diagnóstico calcula scores do alvo nos campos selecionados, limiar na representação `real` do PostgreSQL, elegibilidade, posição global, número de empates, candidatos e top-20. A posição é calculada antes da paginação, incluindo o desempate por identificador.

| Diagnóstico | Interpretação |
|---|---|
| `abaixo_do_limiar` | O score do alvo não atingiu o filtro aproximado inclusivo. Não houve posição na lista. |
| `fora_top5` | O alvo passou no filtro, mas ficou entre as posições 6 e 20. |
| `fora_top20` | O alvo passou no filtro, mas ficou depois da vigésima posição. |
| `no_top5` | O alvo apareceu nas cinco primeiras posições. Isso não decide identidade. |
| `alvo_ausente_da_base` | O identificador-alvo fornecido pelo operador não existe. |
| `negativa_sem_alvo` | Consulta negativa sem pessoa-alvo; posição e score do alvo não se aplicam. |
| `sem_correspondencia_exata` | Em diagnóstico exato, o nome do alvo não foi igual ao termo normalizado. |

`has_target_tie`/`target_ties` informam empates separadamente do diagnóstico principal. Um alvo pode estar no top-5 e ainda empatar com outra pessoa. `top_two_margin=0` indica scores iguais, não identidades iguais. Ausência de segundo candidato produz margem indisponível, não zero. Não há arredondamento antes de filtrar ou ordenar.

```bash
# DATABASE_URL deve ser configurada localmente para o banco sintético de avaliação.
# Não copie sua URL com senha para o Git, slides ou histórico compartilhado.
.venv/bin/python scripts/diagnose_search.py \
  --queries evidencias/extensoes-busca/<id>/queries.json \
  --output runtime/diagnostico-local.json --campo-nome atual --threshold 0.55
```

O utilitário recusa sobrescrever uma saída existente. A avaliação integrada compara os IDs do top-20 do diagnóstico com a resposta HTTP real de cada consulta positiva e negativa. Os testes controlados incluem alvo inexistente, limiar inclusivo, empates e posições 7 e 22. Os testes verificam também os campos de nascimento e a diferença entre ausência de correspondência exata e falha no filtro aproximado.

## Benchmark da população familiar

Perfil familiar de **dez mil pessoas**, com limiar 0,55, API de um processo e OpenTelemetry ativo. A sequência usa os cem positivos congelados da avaliação familiar anterior, alternando nome original para busca exata e termo perturbado para aproximada. A sequência completa, os índices das consultas e os índices dos atores ficam registrados.

- Aquecimento de **30 segundos**, excluído das estatísticas de latência por rodada.
- **Três rodadas de 120 segundos**, a **cinco requisições por segundo**.
- Metade exatas e metade aproximadas, distribuídas por **dez credenciais**; cada credencial fica abaixo da quota de 60/60 s.
- **1.950 requisições previstas**, incluindo aquecimento. Falhas de transporte e HTTP inesperados são preservados.
- Latência HTTP p50/p95 por modalidade e rodada, vazão efetiva, estados HTTP e atraso de agendamento.
- CPU e memória dos processos da API e do PostgreSQL amostradas a cada segundo. O primeiro valor de CPU por PID e medições indisponíveis são `null`.
- CPU em percentual de um núcleo lógico; agregação por grupo somente quando os valores estão disponíveis. PSS e soma RSS são registrados; soma RSS pode contar memória compartilhada mais de uma vez.
- Hardware, versões, população, sequência, contadores e perdas da telemetria acompanham a coleta. Exportações cumulativas não são somadas repetidamente.

Metas locais: p95 exata ≤500 ms e aproximada ≤1 s. Uma meta não atingida é resultado a discutir. A carga não mede saturação, não é um compromisso de serviço e não representa infraestrutura produtiva. O benchmark usa `campo_nome=atual`: o custo de consultar ambos os nomes não é inferido desses números.

A API e o PostgreSQL da instância de benchmark são encerrados ao terminar, inclusive em falha. Se houver perda de telemetria ou divergência entre contador e requisições observadas, a coleta é considerada incompleta. Interrupções preservam observações parciais e nunca produzem aceitação de uma medição completa.

## Execução e evidências

```bash
# Dependências principais já instaladas na .venv; PostgreSQL local preparado:
make extensions PYTHON=.venv/bin/python
# Para gerar os gráficos offline, sem instalar dependências na imagem da API:
.venv/bin/python -m pip install -r requirements-analysis.txt
make charts PYTHON=.venv/bin/python EVIDENCIAS=evidencias/extensoes-busca/<id>
```

O protocolo usa exclusivamente `ext-dev:8041`, `ext-bench:8042`, `ext-docker:8043` e `ext-legacy:8044`. Não resetam nem interrompem as instâncias das entregas anteriores. O Docker deve estar acessível na sessão utilizada. `DOCKER_HOST`/`DOCKER_CONFIG` podem selecionar um daemon e configuração autorizados; o programa não altera grupos nem permissões globais. A instância Compose de teste é encerrada ao final.

O resultado vai para `evidencias/extensoes-busca/<id-UTC>/`. Etapas: `prepare`, `quality`, `benchmark`, `docker`, `final`. É possível executar etapas separadas com `--stage <etapa> --run <diretorio>`, mantendo código e entradas iguais e sem sobrescrever etapas preenchidas. A pasta precisa ser nova quando não se informa `--run`. Uma trava impede execuções simultâneas sobre as mesmas instâncias. Somente `status=complete` em `run.json` e `acceptance.json` aprovado identificam uma coleta completa.

Arquivos centrais: `queries.json`, `freeze.json`, `positive-diagnostics.json`, `negative-diagnostics.json`, `diagnostics.csv`, `quality.json`, `benchmark/`, demonstrações HTTP de nomes de nascimento, migrações dos dois perfis, testes e inventários de preservação. JSON/CSV contêm nomes exclusivamente sintéticos de propósito; não são logs operacionais. Gráficos PNG/SVG são derivados desses resultados, com hashes das fontes em `graficos/fontes.json`.

Os relatórios e a apresentação anteriores permanecem preservados. Estes novos resultados poderão fundamentar a próxima apresentação de quinze minutos, distinguindo avaliações históricas, avaliação adversa e benchmark atual. Não é correto substituir o resultado anterior de 100/100 pelo novo resultado sem explicar que as consultas e o objetivo experimental mudaram.

## Avaliação adversa desta implementação

Coleção: `evidencias/extensoes-busca/20261123T004240119066Z`. Fonte: `quality.json`, com detalhes por alvo em `positive-diagnostics.json`/`diagnostics.csv`.

| Grupo | Alvos no top-5 | MRR@20 |
|---|---:|---:|
| abreviacao | 18/20 | 0.739 |
| erros_combinados | 0/20 | 0.000 |
| homonimos_proximos | 20/20 | 0.825 |
| nomes_curtos | 0/20 | 0.000 |
| sobrenome_omitido | 11/20 | 0.376 |
| transposicao_fim | 20/20 | 1.000 |
| transposicao_inicio | 20/20 | 0.900 |
| transposicao_meio | 20/20 | 0.917 |

No agregado, 109/160 alvos no top-5 (Recall@5=0.68125), MRR@20=0.594631. Houve 50 alvos abaixo do limiar e um entre as posições 6–20. Vinte e três positivos tiveram empate no score do alvo entre candidatos elegíveis; isso é separado da presença no top-5. Das 60 negativas, 49 retornaram candidatos. Não se trata de uma taxa de identificação falsa.

Nomes curtos com transposição e combinação de transposição/omissão tiveram 0/20 neste conjunto deliberadamente difícil. A avaliação não tenta reproduzir a frequência desses casos em registros reais. Os resultados anteriores de 100/100 continuam válidos para seu conjunto anterior, mas não demonstravam robustez nestes novos grupos. Não houve ajuste do algoritmo ou do limiar a partir dessas perdas.

## Benchmark e validação concluídos

Na coleta desta implementação, as **1.950 requisições retornaram HTTP 200**, sem perdas de exportação ou de fila; o contador OpenTelemetry também registrou 1.950 buscas. Os 197 testes passaram sem falhas, erros ou omissões. A validação de nomes de nascimento no Linux e no Docker preservou os identificadores; as migrações e cargas idempotentes preservaram os hashes dos dois perfis. Os 479 arquivos anteriores inventariados permaneceram inalterados.

| Rodada | p50 exata (ms) | p95 exata (ms) | p50 aproximada (ms) | p95 aproximada (ms) | Vazão total (req/s) |
|---|---:|---:|---:|---:|---:|
| 1 | 6.721 | 9.628 | 7.691 | 10.511 | 5.000 |
| 2 | 6.442 | 9.303 | 7.430 | 10.288 | 5.000 |
| 3 | 6.509 | 9.158 | 7.513 | 10.790 | 5.000 |

| Grupo | Pico CPU (% de um núcleo) | Pico PSS (MiB) | Pico soma RSS (MiB) |
|---|---:|---:|---:|
| api | 4.0 | 61.79 | 79.55 |
| postgresql | 2.0 | 31.43 | 111.49 |

São medições do Linux local, em `campo_nome=atual`, com carga leve e controlada; não medem saturação ou capacidade de uma infraestrutura real. A observação inclui 391 amostras de recursos; primeiros valores de CPU por processo são indisponíveis. Os gráficos de recursos incluem aquecimento, ao contrário dos percentis de latência por rodada.

O Docker Desktop estava inicialmente indisponível. A coleta interrompida não foi aceita como benchmark completo. A execução definitiva utilizou o daemon Docker Desktop 24.0.6 disponível, em projeto separado. Houve também uma tentativa temporária com daemon rootless, encerrada antes da coleta definitiva; seus resultados não compõem a aceitação. Não foram alterados grupos, permissões do socket ou a configuração pessoal de credenciais.

Gráficos finais em `graficos/`: recuperação por caso, diagnóstico/negativas, p95 por rodada e recursos. Os PNG/SVG foram gerados a partir dos arquivos medidos e inspecionados visualmente. `graficos-preliminares/` guarda apenas a primeira renderização dos mesmos números. A apresentação e os relatórios anteriores continuam preservados.
