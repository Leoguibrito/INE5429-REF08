# Mini-CIC — REF08 / População familiar

Laboratório acadêmico INE5448/UFSC com dados inteiramente sintéticos. Implementa API FastAPI e PostgreSQL 17 integram consultas de atos/eventos, busca exata e aproximada, autenticação Bearer por hash, papéis, auditoria, limite por ator, reset de instâncias e observabilidade local.

## Extensões de busca e avaliação

A busca agora aceita `campo_nome=atual|nascimento|todos`, em modo exato ou aproximado. O padrão mantém o contrato anterior. Nos modos novos, `correspondencias` informa qual nome correspondeu, preservando o nome atual e o identificador da pessoa; deduplicação ocorre antes da paginação.

O protocolo `make extensions PYTHON=.venv/bin/python` prepara 160 positivos adversos, 60 negativas plausíveis, diagnósticos offline por consulta e o benchmark completo de dez mil pessoas familiares, além de testar nomes de nascimento no Linux e no Compose. Os resultados ficam em coleção independente, sem alterar as evidências anteriores. [Contrato, metodologia e comandos](docs/EXTENSOES_BUSCA.md). A coleta de 22/11/2026 aprovou 197 testes e 1.950 respostas HTTP 200 no benchmark. O conjunto adverso recuperou 109/160 alvos no top-5; são consultas diferentes da avaliação familiar anterior de 100/100. Os diagnósticos e registros numéricos selecionados acompanham o repositório; os gráficos podem ser gerados com os scripts.

## Evidências publicadas e reprodução

O repositório mantém apenas uma [seleção documentada de evidências](evidencias/README.md): resultados consolidados, configuração/versões, consultas congeladas, demonstrações relevantes e registros numéricos que permitem conferir as métricas do artigo. Verifique a seleção sem iniciar serviços com `python3 evidencias/verificar.py`. O inventário `evidencias/artifact-hashes.json` registra tamanho e SHA-256 de cada arquivo selecionado.

Tentativas incompletas, telemetria bruta, exportações operacionais dos resets, logs e gráficos duplicados ficam fora do versionamento. As cópias locais existentes são preservadas. Novas coletas geradas pelos scripts também ficam ignoradas até seleção explícita. As pastas publicadas são recortes de execuções concluídas, não diretórios completos para retomada; para repetir os experimentos, crie novas execuções pelos comandos documentados.

Há duas entradas históricas necessárias: `evidencias/parcial3/queries.json`, lida pelos testes e protocolos de regressão, e `evidencias/familiar-v2/20261117T145853231740Z/queries.json`, usada para fixar a sequência do benchmark familiar. Elas permanecem versionadas. As evidências da Parcial 2 e os demais arquivos da Parcial 3 não são necessários à execução atual. Na Parcial 4 foi mantida apenas a seleção da coleta concluída.

Código, dependências, configurações, fonte IBGE e sementes permitem reproduzir o procedimento. Dados determinísticos devem repetir contagens e hashes nas mesmas condições; latência e consumo de recursos variam conforme a máquina e a carga. Os scripts são a receita, e as evidências publicadas registram os resultados medidos. Credenciais nunca devem ser versionadas.

## População familiar: novas instâncias

Novas instâncias usam **`familiar-v2`**: três gerações, sobrenomes herdados, filiação biológica/adotiva, casamento, união estável e mortalidade com a tábua IBGE 2024 versionada. A geração é procedural; não há treinamento de IA. Instâncias existentes mantêm seu perfil. O perfil **`legado-v1`** reproduz os resultados históricos.

```bash
# Depois da preparação da .venv e do PostgreSQL descrita abaixo:
make local-up PYTHON=.venv/bin/python INSTANCIA=minhafamilia PORTA=8031 LIMIAR=0.55
# Ou Docker Compose, em outra porta/instância:
make up PYTHON=.venv/bin/python EQUIPE=minhafamiliadocker PORTA=8034
# Reproduzir o perfil anterior em uma NOVA instância:
make local-up PYTHON=.venv/bin/python INSTANCIA=meulegado PORTA=8032 PERFIL=legado-v1
```

Os parâmetros opcionais `TAMANHO=1000|10000`, `PERFIL`, `SEMENTE`, `REFERENCIA=2026-01-01` e `REGRAS=arquivo.json` são persistidos. Omiti-los reutiliza a configuração registrada. Mudá-los exige uma nova instância ou `local-reset`/`reset` com `CONFIRMAR=<nome>`. O reset apaga e recria somente o domínio e a auditoria da instância confirmada; exporta antes seus registros operacionais. Credenciais permanecem locais.

A genealogia está em `GET /api/v1/pessoas/{pessoa_id}/familia`, com papel `consulta`, auditoria obrigatória e limite compartilhado. Retorna a pessoa e ancestrais até os avós, vínculos tipados e nomes atual/de nascimento. Exemplo completo, regras, fonte demográfica e avaliação: [docs/POPULACAO_FAMILIAR.md](docs/POPULACAO_FAMILIAR.md).

## Parcial 4: reproduzir a avaliação histórica (`legado-v1`)

O núcleo foi consolidado com identificação de instância, prontidão que verifica estrutura/permissões e reinício quando código, configuração ou autenticação mudam. O algoritmo de busca e o normalizador continuam os mesmos. O perfil consolidado usa **limiar 0,55**; o padrão de desenvolvimento genérico permanece **0,30**.

Referência: Linux x86-64 / Ubuntu 22.04, Python 3.10, PostgreSQL 17.11. Dependências isoladas na `.venv`; pacotes PostgreSQL extraídos em `.deps/` com verificação SHA-256, sem instalação global. São necessários `dpkg-deb` e as bibliotecas do sistema exigidas pelos pacotes.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
.venv/bin/python scripts/local_runtime.py prepare
make unit PYTHON=.venv/bin/python
make partial4 PYTHON=.venv/bin/python
make report4
```

Reserve **8011–8014**. O protocolo usa somente `p4a`, `p4b`, `p4eval` e `p4falha`; não opera sobre as instâncias das entregas anteriores. Executa migração/carga, testes PostgreSQL, parada real do banco, revogação/restauração de INSERT na auditoria, teste real da janela de 60 s, avaliação da busca, três rodadas de carga e três resets de A com B atendendo. Reconstrói somente a instância nomeada `p4a`, confirmando explicitamente seu nome. Auditoria e telemetria são arquivadas antes dos resets. A limpeza encerra os serviços do laboratório inclusive em falhas; as permissões temporariamente revogadas são restauradas.

Cada execução leva aproximadamente **nove minutos**, mais a preparação, e cria `evidencias/parcial4/<id>/`. Não sobrescreve diretórios preenchidos. `run.json` informa estado e etapas; apenas `status=complete` indica coleta concluída. `acceptance.json` distingue execução funcional e metas experimentais: não se deve interpretar a mera existência dos arquivos como aprovação.

```bash
# Identificar explicitamente uma nova execução:
make partial4 PYTHON=.venv/bin/python RUN_ARGS="--run-id minha-execucao"
# Retomar apenas etapas pendentes, com o MESMO código/configuração:
make partial4 PYTHON=.venv/bin/python RUN_ARGS="--resume minha-execucao"
# Outro conjunto de instâncias/portas para execução independente:
make partial4 PYTHON=.venv/bin/python RUN_ARGS="--prefix p4x --port-base 8021"
```

A retomada recusa alterações de código/configuração e execuções já concluídas. Uma trava impede dois protocolos simultâneos no mesmo checkout. Não encerre o terminal durante o protocolo; se ele for interrompido, confira `cleanup.json` e as etapas em `run.json`. A coleta inclui resultados JSON/CSV, logs minimizados, versões, hashes e comandos sanitizados. Nenhuma senha ou token deve ser copiado para o repositório. Detalhes e limites: [docs/PARCIAL4.md](docs/PARCIAL4.md).

## Demonstração manual

O protocolo encerra as instâncias ao terminar. Para apresentar a API:

```bash
make local-up PYTHON=.venv/bin/python INSTANCIA=p4a PORTA=8011 LIMIAR=0.55
make local-demo PYTHON=.venv/bin/python INSTANCIA=p4a PORTA=8011 EVIDENCIAS=runtime/demo4
make local-down PYTHON=.venv/bin/python INSTANCIA=p4a PORTA=8011
```

Abra `http://127.0.0.1:8011/docs`. O cliente HTTPX lê as credenciais locais sem imprimi-las e demonstra atos, eventos, buscas, auditoria e recusas. O Swagger exige informar o token para rotas protegidas; não o exponha na apresentação. Confirme `X-MiniCIC-Instance: p4a` nas respostas. A API publica somente loopback, e o PostgreSQL usa socket Unix privado sem listener TCP.

Para executar somente a suíte integrada:

```bash
make local-test PYTHON=.venv/bin/python INSTANCIA=p4a PORTA=8011 EVIDENCIAS=runtime/testes4
```

O teste usa banco dedicado terminado em `_test`. Nunca forneça um banco de produção. A porta é persistida por instância; reutilize o valor registrado. O comando recusa porta ocupada por outro processo. O nome nativo padrão anterior `local` continua disponível.

## Dados, contratos e segurança

A população usa Faker `pt_BR`, semente 42 e referência `2026-01-01`. No novo perfil `familiar-v2`, mil pessoas geram 1.727 atos, 1.206 filiações e 1.730 eventos; dez mil geram 17.191 atos, 12.050 filiações e 17.216 eventos. No perfil histórico `legado-v1`, são 1.200/12.000 atos e 1.200/12.000 eventos, respectivamente. Há dez serventias fictícias. Identificadores começam com `SYN-`; não há CPF, documento oficial, contato ou endereço. Coerência familiar não implica representatividade demográfica.

A carga valida vínculos e cronologia. Repetições iguais não duplicam dados; divergências são rejeitadas. O hash canônico ordena o domínio em JSON UTF-8 e exclui credenciais, auditoria e horários operacionais.

| Operação | Acesso / comportamento |
|---|---|
| `GET /health/live` | Público; processo ativo, inclusive com banco parado |
| `GET /health/ready` | Público; banco, colunas, extensão e permissões de leitura/auditoria; 503 em falha |
| `GET /api/v1/atos` | `consulta`; filtros `tipo` (inclui `uniao_estavel`) e `serventia_id` |
| `GET /api/v1/atos/{ato_id}` | `consulta`; detalhe e participações |
| `GET /api/v1/atos/{ato_id}/eventos` | `consulta`; eventos |
| `GET /api/v1/busca` | `consulta`; `modo=exata` ou `aproximada`, parâmetro `termo` |
| `GET /api/v1/pessoas/{pessoa_id}/familia` | `consulta`; genealogia de profundidade fixa 2, até 21 pessoas |
| `GET /api/v1/auditoria` | Somente `auditoria`; registros operacionais |

São oito operações OpenAPI; as modalidades de busca compartilham uma operação. Paginação: padrão 20, máximo 50, `offset>=0` e `offset+limit<=1000`. Termo normalizado: 3–120 caracteres. Busca exata aplica NFKD, remoção de acentos, caixa e espaços. Aproximada usa GIN para candidatos e `similarity()` do `pg_trgm`, com limiar inclusivo por transação, ordem por score/ID e paginação posterior. A resposta exata mantém o contrato; a aproximada acrescenta `similaridade`. Homônimos ficam separados. Pontuação textual não é probabilidade de identidade. [Especificação da busca](docs/BUSCA_APROXIMADA.md).

Tokens opacos aleatórios são armazenados em `.secrets/<instancia>/credentials.json`; a API lê hashes em `auth.json`. Diretório 0700 e arquivos 0600. Instâncias novas possuem dez atores adicionais de consulta para o ensaio. Código/configuração ou conteúdo do arquivo de autenticação alterado provocam reinício da API nomeada no próximo `local-up`; não há serviço de rotação centralizado.

Cada ator válido pode fazer até 60 requisições em janela móvel de 60 s, compartilhada entre rotas protegidas. Excesso retorna 429 com `Retry-After`. Recusas por papel contam na janela do ator; credenciais desconhecidas não criam estado. A API executa um único processo; reiniciar apaga os contadores. Erros 401/403/404/422/429/503 trazem somente código e identificador de requisição, com `X-Request-ID` e identificação da instância.

Auditoria registra UTC, ator/desconhecido, operação padronizada, status, duração e IDs de requisição/trace. Não inclui tokens, termos, SQL ou dados do domínio. É persistida antes de liberar a resposta com dados; se falhar, retorna 503. O acesso à auditoria também é auditado, depois de preparar a listagem. A conta da API permite SELECT no domínio e SELECT/INSERT em auditoria, sem UPDATE/DELETE. O administrador local permanece confiável e capaz de alterar registros.

OpenTelemetry exporta JSONL em `runtime/<instancia>/telemetry/`, com amostragem 100%, fila de 2.048 spans, lotes e métricas a cada 5 s. Arquivos rotativos: 8 MB e três backups. `export-status.json` informa falhas/descartes ao encerrar. Telemetria não bloqueia consultas; uma exportação incompleta invalida a medição afetada. Retenção dos históricos arquivados exige ação do operador.

## Metodologia e limitações

O protocolo mantém o limiar 0,55 e não refaz o ajuste da Parcial 3. Os conjuntos antigos são regressão. O novo conjunto tem semente 404, cem positivos, vinte por estrato e alvos excluídos dos conjuntos anteriores. Arquivos e configuração são congelados antes da avaliação. Negativas ficam fora dos denominadores de Recall@5 e MRR@20. Alterações motivadas pelos resultados reservados exigem outro conjunto identificado.

A carga usa 5 req/s, dez credenciais, 30 s de aquecimento e três rodadas de 120 s. Metade das buscas é exata, com cem nomes distintos; a outra metade usa suas perturbações. A mudança em relação ao nome exato fixo da Parcial 3 impede atribuir diferenças de latência exclusivamente ao código. HTTP é referência para p50/p95; contadores OpenTelemetry cumulativos são analisados por diferenças. CPU/PSS/RSS são coletados por processo, sem imputar zero a medidas ausentes.

As metas são locais e experimentais. Dados e perturbações artificiais, tamanho da amostra, homônimos e transposições limitam conclusões. Não há resolução de identidade, proteção contra administrador, limitador distribuído ou comprovação de conformidade jurídica. Redis, interface gráfica, Collector, federação e integração com outra PoC não foram incluídos.

## Docker, relatório e histórico

```bash
make up EQUIPE=a PORTA=8001
make demo EQUIPE=a PORTA=8001 PYTHON=.venv/bin/python
make down EQUIPE=a
make report4
```

Compose mantém dois serviços, API em loopback e banco sem porta publicada; o transporte de credenciais é selecionado sem reescrever arquivos nativos. Autenticação e arquivos operacionais usam volumes nomeados, evitando a diferença de UID dos bind mounts do Docker Desktop. Um contêiner temporário prepara esses volumes; a API permanente executa sem root. Os arquivos operacionais são copiados para `runtime/<equipe>/` após a inicialização e antes do encerramento. `down` preserva os volumes.

**Execução com Docker validada em 17/11/2026:** PostgreSQL 17.11, perfil de mil pessoas, limiar 0,55, 14 casos HTTP aprovados, carga idempotente e recuperação após parada real do banco sem reinício da API. As métricas de qualidade e desempenho da Parcial 4 continuam sendo do Linux nativo. [Comandos e correções para Docker Desktop](docs/DOCKER_WORKSHOP.md). Evidências independentes em `evidencias/docker-workshop/20261117T141013Z/`. Não execute APIs nativas e Compose na mesma porta.

O artigo final é entregue separadamente, com o endereço do repositório em anexo. As pastas `Relatorio/` e `Apresentacao/` ficam fora do Git; compilar documentos acadêmicos exige seus arquivos locais, `latexmk`, pdfLaTeX e Biber e não é requisito para executar a PoC. As entregas anteriores permanecem locais. A política da seleção versionada está em [evidencias/README.md](evidencias/README.md).

`experiments.py`, `verify_partial3.py` e `collect_evidence.py` são executores históricos com destinos antigos; não são necessários para a Parcial 4. Não os execute para atualizar a entrega atual. O protocolo novo cria seu próprio inventário de preservação e não exige atualizar manualmente arquivos de entregas anteriores.
