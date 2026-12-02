# Mini-CIC — ambiente experimental de registros civis

O Mini-CIC é um laboratório acadêmico da UFSC para experimentar consultas e integrações com registros civis inteiramente sintéticos. Reúne uma API FastAPI, PostgreSQL 17, geração reproduzível de dados, busca por nomes, controle de acesso, auditoria e observabilidade.

O projeto permite estudar o funcionamento desses componentes em um ambiente local. A população gerada não representa integralmente a população brasileira, e os candidatos retornados pela busca não constituem identificação de pessoas.

## Funcionalidades

- Consultas de atos de nascimento, casamento, união estável e óbito, com participações e eventos relacionados.
- População familiar com três gerações, filiação biológica/adotiva, sobrenomes herdados e nomes de nascimento preservados.
- Busca exata e aproximada pelo nome atual, pelo nome de nascimento ou por ambos, com paginação e tratamento de homônimos.
- Autenticação Bearer, papéis de consulta/auditoria e limitação compartilhada de requisições.
- Auditoria persistente antes da liberação de dados, prontidão da API e telemetria local com OpenTelemetry.
- Instâncias isoladas, carga idempotente e reset reproduzível.
- Testes, avaliações de recuperação, benchmark HTTP e verificação das evidências publicadas.

A geração é procedural e estatística, com Faker `pt_BR` e uma tábua de mortalidade do IBGE versionada em `dados/demografia/`. Não há treinamento de modelos de IA.

## Requisitos e instalação

Os comandos abaixo usam Bash e devem ser executados na raiz do repositório. No Windows, utilize um ambiente Linux no WSL2 com acesso ao Docker Desktop; os scripts não foram preparados para execução nativa no PowerShell.

| Requisito | Uso |
|---|---|
| Git, GNU Make e Python 3.10 com suporte a `venv` | Preparação e execução dos comandos do projeto |
| Docker com Compose e acesso ao daemon | Execução em contêineres e validação completa com Compose |
| Linux x86-64 compatível com Ubuntu 22.04, `dpkg-deb` e bibliotecas exigidas pelos pacotes PostgreSQL | Execução nativa e benchmark local; ambiente de referência validado |
| Acesso à internet na preparação inicial | Instalação das dependências, imagens e pacotes fixados |

```bash
git clone https://github.com/Leoguibrito/INE5429-REF08.git
cd INE5429-REF08
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
```

As dependências Python ficam isoladas na `.venv`. Não é necessário criar um arquivo `.env` manualmente: os executores geram a configuração e as credenciais de laboratório por instância.

## Executar com Docker Compose

Confira o acesso ao Docker e inicie uma instância de mil pessoas:

```bash
docker info
MINICIC_THRESHOLD=0.55 make up PYTHON=.venv/bin/python EQUIPE=demo PORTA=8001
```

O comando constrói a imagem, inicia PostgreSQL 17, aplica migrações, carrega a população e aguarda a API ficar pronta.

- Documentação interativa: `http://127.0.0.1:8001/docs`.
- Processo ativo: `http://127.0.0.1:8001/health/live`.
- Banco, estruturas e permissões disponíveis: `http://127.0.0.1:8001/health/ready`.

Para demonstrar as consultas e encerrar os serviços:

```bash
make demo PYTHON=.venv/bin/python EQUIPE=demo PORTA=8001
make down PYTHON=.venv/bin/python EQUIPE=demo
```

A demonstração grava respostas sanitizadas em `runtime/demo.json`. O encerramento preserva os volumes do banco. A API é publicada somente em `127.0.0.1`; o PostgreSQL não possui porta publicada no host. Redes e volumes são separados por projeto Compose. Detalhes de configuração: [execução com Docker](docs/DOCKER_WORKSHOP.md).

## Executar no Linux sem contêineres

Prepare o PostgreSQL local uma vez e inicie a API:

```bash
.venv/bin/python scripts/local_runtime.py prepare
make local-up PYTHON=.venv/bin/python INSTANCIA=localdemo PORTA=8002 LIMIAR=0.55
```

A preparação baixa pacotes fixados, verifica seus hashes e os extrai em `.deps/`, sem instalar o PostgreSQL globalmente. Cada instância usa um cluster próprio e um socket Unix privado, sem listener TCP do banco.

Abra `http://127.0.0.1:8002/docs`. Para demonstrar e encerrar:

```bash
make local-demo PYTHON=.venv/bin/python INSTANCIA=localdemo PORTA=8002 EVIDENCIAS=runtime/demo-local
make local-down PYTHON=.venv/bin/python INSTANCIA=localdemo PORTA=8002
```

A saída da demonstração fica em `runtime/demo-local/demo.json`. Use nomes e portas diferentes para instâncias distintas. Não reutilize o mesmo nome entre execução nativa e Compose.

## Consultar a API

O cliente HTTPX de demonstração lê as credenciais locais e exercita consultas, buscas, auditoria e acessos recusados. Para usar o Swagger, informe no botão **Authorize** o token do papel desejado, disponível em `.secrets/<instancia>/credentials.json`. As credenciais são geradas automaticamente e não devem ser copiadas para o repositório.

| Operação | Acesso e finalidade |
|---|---|
| `GET /health/live` | Público; indica processo ativo |
| `GET /health/ready` | Público; retorna 503 quando banco, esquema ou permissões não estão prontos |
| `GET /api/v1/atos` | Papel `consulta`; lista atos com filtros `tipo` e `serventia_id` |
| `GET /api/v1/atos/{ato_id}` | Papel `consulta`; detalha ato e participações |
| `GET /api/v1/atos/{ato_id}/eventos` | Papel `consulta`; lista os eventos de um ato |
| `GET /api/v1/busca` | Papel `consulta`; busca pessoas por nome |
| `GET /api/v1/pessoas/{pessoa_id}/familia` | Papel `consulta`; retorna ascendência até os avós |
| `GET /api/v1/auditoria` | Papel `auditoria`; consulta registros operacionais |

A busca recebe `termo`, `modo=exata|aproximada` e `campo_nome=atual|nascimento|todos`. O padrão é pesquisar o nome atual. Nos demais campos, a resposta informa as correspondências e reúne os resultados de cada pessoa pelo mesmo identificador antes de paginar.

O modo exato compara nomes normalizados por igualdade. O aproximado usa trigramas do PostgreSQL, ordenando por similaridade decrescente e identificador crescente. O limiar é configurado no servidor; o cliente não pode alterá-lo. A paginação usa 20 itens por padrão, no máximo 50 por página e janela de mil resultados. Homônimos permanecem pessoas distintas, mesmo com similaridade 1,0.

Exemplo no perfil familiar de mil pessoas, semente 42: a pessoa `SYN-PESSOA-000774` possui nome de nascimento **Cecília Teixeira Fogaça** e nome atual **Cecília Araújo Ribeiro** após uma adoção sintética. A busca por nome de nascimento e a genealogia preservam o mesmo identificador. Consulte [contrato e exemplos de busca](docs/EXTENSOES_BUSCA.md) e [modelo familiar](docs/POPULACAO_FAMILIAR.md).

## Configurar os dados e reiniciar uma instância

Novas instâncias usam o perfil `familiar-v2`. O perfil `legado-v1` permanece disponível para regressão.

| Parâmetro | Valores / padrão de uma nova população |
|---|---|
| `TAMANHO` | `1000` ou `10000`; padrão `1000` |
| `PERFIL` | `familiar-v2` ou `legado-v1`; padrão `familiar-v2` |
| `SEMENTE` | Padrão `42` |
| `REFERENCIA` | Padrão `2026-01-01` |
| `REGRAS` | Caminho de um JSON com políticas familiares alternativas |

Perfil, tamanho, semente, referência e regras são persistidos em `runtime/<instancia>/population.json`. Omiti-los reutiliza a população registrada. O manifesto `runtime/<instancia>/manifest.json` contém contagens, versões e hash canônico do domínio. Uma carga equivalente não duplica dados; mudar a população exige nova instância ou reset confirmado.

```bash
# Instância nativa independente com dez mil pessoas:
make local-up PYTHON=.venv/bin/python INSTANCIA=populacao-grande PORTA=8003 TAMANHO=10000 LIMIAR=0.55
# Gerar somente os dados e seu manifesto, sem iniciar serviços:
make data PYTHON=.venv/bin/python PERFIL=familiar-v2 TAMANHO=1000
```

A geração offline grava `runtime/dataset.json` e seu manifesto. O hash exclui credenciais, auditoria e horários operacionais. Com mil pessoas, a configuração familiar padrão produz 1.727 atos, 1.206 filiações e 1.730 eventos.

O limiar não é um parâmetro de geração. Os exemplos usam **0,55**, valor congelado nas avaliações. Na execução nativa, passe `LIMIAR=0.55`; no Compose, use `MINICIC_THRESHOLD=0.55`. O padrão genérico, quando não informado, é **0,30**.

O reset abaixo apaga e recria o domínio e a auditoria **somente da instância confirmada**, arquivando antes seus registros operacionais:

```bash
make local-reset PYTHON=.venv/bin/python INSTANCIA=localdemo PORTA=8002 LIMIAR=0.55 CONFIRMAR=localdemo
# Alternativa para a instância Compose:
MINICIC_THRESHOLD=0.55 make reset PYTHON=.venv/bin/python EQUIPE=demo CONFIRMAR=demo
```

Credenciais e outras instâncias permanecem preservadas. A recarga é transacional; dados inválidos provocam rollback. [Regras, parâmetros e limitações da população](docs/POPULACAO_FAMILIAR.md).

## Executar os testes

Para rodar os testes sem integração:

```bash
make unit PYTHON=.venv/bin/python
```

Para executar a suíte com PostgreSQL real, prepare o ambiente nativo e use uma instância dedicada:

```bash
make local-test PYTHON=.venv/bin/python INSTANCIA=teste PORTA=8004 LIMIAR=0.55 EVIDENCIAS=runtime/testes
```

O executor cria/usa um banco terminado em `_test` e grava `runtime/testes/pytest.txt` e `runtime/testes/pytest.xml`. Ele inicia o banco necessário; a API não precisa estar previamente atendendo. Use `make local-down PYTHON=.venv/bin/python INSTANCIA=teste PORTA=8004` ao terminar. Não aponte os testes para bancos produtivos.

## Conferir os resultados publicados

A pasta [evidencias/](evidencias/README.md) contém uma seleção das medições existentes e das entradas necessárias à reprodução. Para conferir hashes, recalcular Recall@5/MRR@20 e verificar os percentis do benchmark, sem iniciar serviços nem executar novos experimentos:

```bash
python3 evidencias/verificar.py
```

A seleção inclui as seguintes medições da coleta de 22/11/2026:

| Medida | Resultado registrado |
|---|---|
| Suíte completa | 197 testes aprovados, sem falhas, erros ou omissões |
| Recuperação adversa | 109/160 alvos no top-5; Recall@5 de 68,1% e MRR@20 de 0,595 |
| Diagnóstico das perdas | 50 alvos abaixo do limiar e um na posição 11 |
| Consultas negativas | 49/60 retornaram candidatos |
| Benchmark familiar | 1.950 respostas HTTP 200, incluindo aquecimento, com telemetria íntegra |
| Latência p95 por rodada | Exata: 9,63 / 9,30 / 9,16 ms; aproximada: 10,51 / 10,29 / 10,79 ms |

Os resultados completos por grupo, configurações e protocolos estão em [avaliação da busca](docs/EXTENSOES_BUSCA.md). Recall@5 mede a presença do identificador-alvo entre os cinco primeiros candidatos. As negativas ficam fora dos denominadores positivos, e retornar candidatos não equivale a identificar uma pessoa.

O inventário `evidencias/artifact-hashes.json` lista os arquivos selecionados. Tentativas incompletas, telemetria bruta, exportações operacionais dos resets e gráficos derivados ficam fora do versionamento. As pastas publicadas são recortes documentais, não diretórios completos para retomada. Preserve as consultas congeladas incluídas na seleção: os protocolos as utilizam como entradas de regressão e de benchmark.

## Gerar uma nova avaliação e suas evidências

A avaliação completa usa **Linux nativo e Docker Compose**. Instale as dependências, execute `scripts/local_runtime.py prepare` conforme indicado acima e confirme `docker info` antes de iniciar:

```bash
make extensions PYTHON=.venv/bin/python
```

O protocolo prepara as instâncias `ext-dev`, `ext-bench`, `ext-docker` e `ext-legacy`, nas portas **8041–8044**. Executa testes, verifica migrações dos dois perfis, produz consultas adversas e diagnósticos, mede desempenho e valida a busca por nome de nascimento no Linux e no Compose.

O benchmark usa dez mil pessoas, limiar 0,55, dez credenciais, cinco requisições/s, 30 segundos de aquecimento e três rodadas de 120 segundos. OpenTelemetry permanece ativo. Não execute outro protocolo com essas mesmas instâncias/portas simultaneamente.

A nova coleção é criada em `evidencias/extensoes-busca/<id-UTC>/`. O caminho também fica em `runtime/search-runpath`. Para abrir os resultados no terminal:

```bash
COLETA_BUSCA="$(cat runtime/search-runpath)"
cat "$COLETA_BUSCA/tests.json"
cat "$COLETA_BUSCA/quality.json"
cat "$COLETA_BUSCA/benchmark/benchmark.json"
cat "$COLETA_BUSCA/acceptance.json"
```

| Arquivo gerado | Conteúdo |
|---|---|
| `run.json` | Estado, configuração, versões/hashes de código e etapas |
| `queries.json` e `freeze.json` | Consultas e configuração congeladas antes da avaliação |
| `tests.json` e `tests/pytest.xml` | Resultado consolidado e registros dos testes |
| `quality.json` | Recall@5, MRR@20, estratos e negativas |
| `positive-diagnostics.json` e `negative-diagnostics.json` | Diagnóstico de filtragem, posição e candidatos por consulta |
| `benchmark/benchmark.json` | Latência, vazão e resultados por rodada/modalidade |
| `benchmark/http-raw.json` e `benchmark/resources.json` | Requisições e amostras de CPU/memória |
| `benchmark/telemetry-validation.json` | Conferência da telemetria e das perdas |
| `acceptance.json` | Verificações de aceitação da execução |

Somente `run.json` com `status=complete` e aceitação aprovada identifica uma execução completa. Aprovação funcional não implica atingir a meta de recuperação: o conjunto adverso publicado ficou abaixo da referência de Recall@5 de 90%. Uma interrupção preserva saídas parciais e não comprova conclusão. As etapas `prepare`, `quality`, `benchmark`, `docker` e `final` podem ser executadas separadamente em uma coleção nova/compatível, conforme a [documentação do protocolo](docs/EXTENSOES_BUSCA.md).

### Gerar gráficos

Após concluir uma nova coleta, instale as dependências opcionais de análise e use o caminho registrado:

```bash
.venv/bin/python -m pip install -r requirements-analysis.txt
COLETA_BUSCA="$(cat runtime/search-runpath)"
make charts PYTHON=.venv/bin/python EVIDENCIAS="$COLETA_BUSCA"
```

Os gráficos de recuperação, diagnóstico/negativas, latência e recursos são gravados em `graficos/`, nos formatos SVG e PNG. O gerador exige que essa subpasta ainda não exista. As dependências de análise não são instaladas na imagem da API.

### Avaliar a população familiar

Para avaliar também as regras familiares, a mortalidade, os resets e os dois perfis:

```bash
make family PYTHON=.venv/bin/python
COLETA_FAMILIA="$(cat runtime/family-runpath)"
MINICIC_THRESHOLD=0.55 .venv/bin/python scripts/family_evaluation.py --stage docker --run "$COLETA_FAMILIA"
.venv/bin/python scripts/family_evaluation.py --stage final --run "$COLETA_FAMILIA"
```

Esse protocolo reserva **8031–8035** e gera `mortality.json`, `generation-hashes.json`, `resets.json`, manifestos, resultados de busca e validações de Compose em uma coleção própria. A avaliação de mortalidade usa cem mil vidas sem censura e sem as restrições familiares. Esse executor mantém instâncias disponíveis para demonstração; as instruções de encerramento estão na [documentação da população](docs/POPULACAO_FAMILIAR.md).

Novas coleções ficam ignoradas pelo Git até seleção explícita. Dados determinísticos devem repetir contagens e hashes com a mesma configuração e dependências; latência, CPU e memória variam com a máquina e a carga. Não recalibre o limiar pelos resultados reservados nem apresente uma repetição como avaliação inédita.

## Organização e limites

| Diretório | Responsabilidade |
|---|---|
| `minicic/` | API, domínio, consultas, geração, autenticação, auditoria e telemetria |
| `migrations/` | Migrações Alembic do PostgreSQL |
| `scripts/` | Preparação, execução, demonstração e avaliação |
| `tests/` | Testes automatizados |
| `dados/demografia/` | Fonte IBGE original e representação normalizada para geração offline |
| `docs/` | Contratos, regras dos dados e protocolos detalhados |
| `evidencias/` | Entradas congeladas e resultados selecionados |
| `runtime/`, `.secrets/` e `.deps/` | Estado local, credenciais e dependências extraídas; fora do Git |

Cada credencial válida admite 60 requisições em janela móvel de 60 segundos, compartilhada entre rotas protegidas. O limitador fica em memória de um único processo e perde seus contadores no reinício. O papel `auditoria` não concede acesso ao domínio. Se a auditoria não puder ser persistida, uma consulta não libera dados e retorna 503.

Logs, auditoria e telemetria minimizam conteúdo: não devem registrar tokens, termos pesquisados, SQL ou corpos das respostas. As consultas de avaliação e demonstrações contêm nomes sintéticos intencionalmente. O administrador local permanece confiável e capaz de alterar banco e arquivos.

O projeto não mede saturação nem oferece garantias produtivas ou conformidade jurídica. Dados artificiais, carga local e integração com outra PoC ainda não demonstrada são limitações distintas. Coerência familiar não implica representatividade demográfica; similaridade textual não é probabilidade de identidade. Redis, interface gráfica, serviços externos de observabilidade, federação e treinamento de modelos estão fora do recorte implementado.
