# Mini-CIC — REF-08 / Entrega Parcial 2

Protótipo inicial para INE5448/UFSC, com dados inteiramente sintéticos. Implementa API FastAPI, PostgreSQL 17, migração Alembic, carga reproduzível, consultas de atos/eventos, busca **exata**, autenticação Bearer por hash e autorização por papel.

## Estado desta entrega

O laboratório foi executado com PostgreSQL **17.11** local e Python **3.10.12**, com dependências isoladas em `.venv`. O Docker Compose está preparado; a execução por containers depende de acesso ao daemon. O relatório registra essa diferença. Busca aproximada, auditoria, limites de frequência, reset A/B e OpenTelemetry permanecem como próximos incrementos do núcleo; Redis continua opcional.

O relatório está em `Relatorio/relatorio-ref08-parcial2.pdf`; a especificação da busca aproximada está em [docs/BUSCA_APROXIMADA.md](docs/BUSCA_APROXIMADA.md). Evidências executadas ficam em [evidencias/parcial2](evidencias/parcial2).

## Dependências e dados

`requirements.in` registra as faixas usadas na resolução; **`requirements.lock` fixa todas as versões** instaladas, inclusive transitivas. Para reproduzir:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
```

O perfil inicial tem mil pessoas, dez serventias, 1.200 atos (1.000 nascimentos, cem casamentos e cem óbitos), 1.300 participações e 1.200 eventos. Semente 42, Faker `pt_BR` e referência temporal `2026-01-01`. Os primeiros dois indivíduos têm o mesmo nome fictício para exercitar homônimos. Os dados não têm CPF, documento oficial, contato ou endereço. O perfil é didático, com datas simplificadas, e não representa a população real.

```bash
.venv/bin/python -m minicic.data generate --output runtime/dataset.json
```

O hash canônico inclui apenas dados de domínio, em JSON UTF-8 ordenado. A carga é transacional e idempotente: repetições iguais não duplicam dados, e conteúdo divergente ou incompleto cancela a carga. Credenciais, horários operacionais e evidências não participam do hash.

## Execução por Docker Compose

Requer Docker Engine acessível e Compose v2. Nenhuma porta do banco é publicada.

```bash
make up EQUIPE=a PORTA=8001
make demo EQUIPE=a PORTA=8001 PYTHON=.venv/bin/python
make down EQUIPE=a
```

`make up` prepara segredos locais, constrói a API, aguarda o banco, aplica migrações/carga e configura o usuário leitor antes de iniciar a API. Pode ser repetido para a mesma instância. A API usa apenas a credencial leitora; migrações e carga usam a credencial administrativa no comando temporário. Cada projeto tem redes, volumes e credenciais próprios. `down` preserva o volume. Reset destrutivo e comprovação de independência A/B não fazem parte desta parcial.

Os segredos ficam em `.secrets/<equipe>/`, com arquivos 0600; não são versionados. `credentials.json` contém os tokens do cliente; `auth.json` contém os hashes para a API. Não imprima esses arquivos nem copie valores para documentação ou evidências. A alteração de tokens exige reiniciar a API. Evite `docker compose config` sem `--quiet`, pois sua saída pode incluir valores secretos.

## Execução local usada na validação

Alternativa para **Linux x86-64 baseado em Ubuntu 22.04**, utilizada porque o daemon Docker não estava acessível. Usa o mesmo modelo/API e PostgreSQL 17 real. O script baixa pacotes oficiais do PGDG, verifica SHA-256 e extrai em `.deps/postgresql`; não instala pacotes globais. Requer `dpkg-deb` e as bibliotecas de sistema listadas pelos pacotes. Os downloads usam HTTPS com validação de certificado.

```bash
.venv/bin/python scripts/local_runtime.py prepare
make local-up PYTHON=.venv/bin/python
make local-test PYTHON=.venv/bin/python
make local-demo PYTHON=.venv/bin/python
PYTHONPATH=. .venv/bin/python scripts/collect_evidence.py
make local-down PYTHON=.venv/bin/python
```

O banco local utiliza somente um socket Unix privado em `runtime/local/`; `listen_addresses` fica vazio. A API escuta em `127.0.0.1:8001`. Usuário não privilegiado administra apenas esse diretório e processos. Em ambiente com sandbox, iniciar serviços e acessá-los pode exigir autorização do executor. O script não altera as permissões do Docker.

`local-up` pode ser repetido sem duplicar dados. `local-down` encerra somente o servidor da API identificado pelo projeto e o cluster local; preserva os dados e segredos. Os pacotes binários são fixados no script, e suas origens/hashes estão em `evidencias/parcial2/postgresql-packages.json`.

## Contratos da API

| Operação | Acesso / comportamento |
|---|---|
| `GET /health/live` | Público; processo ativo. |
| `GET /health/ready` | Público; conexão com o banco, 503 se indisponível. |
| `GET /api/v1/atos` | Papel `consulta`; filtros `tipo` e `serventia_id`. |
| `GET /api/v1/atos/{ato_id}` | Papel `consulta`; inclui participantes e nomes fictícios. |
| `GET /api/v1/atos/{ato_id}/eventos` | Papel `consulta`; eventos do ato. |
| `GET /api/v1/busca` | Papel `consulta`; `termo` e `modo=exata`. |
| `GET /docs` e `/openapi.json` | Documentação dos contratos disponíveis, sem dados do domínio. |

Listas usam `items`, `limit` e `offset`. Padrão 20 itens, máximo 50; offset não negativo; `offset + limit > 1000` retorna 422. Ordenação por identificador. A igualdade usa NFKD, remoção de acentos, `casefold` e padronização de espaços. O termo deve ter três a 120 caracteres após normalização. Homônimos permanecem distintos; pontuação e busca aproximada não estão disponíveis.

Ausência de credencial, token inválido ou esquema inadequado retorna 401; token do papel `auditoria` não concede consulta e retorna 403; ato inexistente retorna 404; entrada inválida e `modo=aproximada` retornam 422; falhas do banco retornam 503. Erros são minimizados e incluem `request_id`, também enviado em `X-Request-ID`. Não se divulga SQL, token ou entrada rejeitada. Uvicorn roda com `--no-access-log`, e não registra URLs/termos de consulta.

O papel `auditoria` existe para demonstrar a separação de acesso; a rota de auditoria ainda não foi implementada. A janela de paginação não impede toda enumeração, e o limite de frequência de 60 consultas/minuto continua previsto. O laboratório não protege contra o administrador do host e não oferece garantias de produção.

## Testes e evidências

Os testes de integração exigem PostgreSQL 17 e um banco **dedicado**, com nome terminado em `_test`. A fixture aplica migrações e limpa apenas as tabelas de domínio desse banco. Nunca use um banco com dados que devam ser preservados.

O comando `local-test` configura esse banco e registra resultados em `pytest.txt` e `pytest.xml`. Para um PostgreSQL externo, defina `TEST_DATABASE_URL` por configuração local protegida e execute `.venv/bin/python -m pytest -q`. Sem essa variável, os testes de integração são marcados como pulados; isso não constitui aprovação integrada.

A suíte cobre dados e normalização, saúde, autenticação por rota, papéis, filtros, paginação, homônimos, entradas adversariais, referências/cronologia e idempotência. O caso 503 injeta uma falha controlada na conexão SQLAlchemy e verifica recuperação, sem desligar fisicamente o banco. O cliente de demonstração faz 12 requisições HTTP contra a API real. Os testes passaram com um aviso de depreciação do adaptador TestClient/HTTPX, sem falha de execução.

Três gerações equivalentes verificam o hash do domínio; **não são três ciclos de reset**. Recall@5, MRR@20 e benchmark p50/p95/recursos ainda não foram medidos. A metodologia futura está documentada e preserva conjuntos separados de ajuste e avaliação.

Para compilar o relatório:

```bash
make report
```
