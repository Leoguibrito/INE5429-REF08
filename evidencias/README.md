# Evidências selecionadas do Mini-CIC

Esta pasta versiona uma seleção das medições que sustentam o artigo final e as entradas congeladas necessárias à reprodução. Não é uma cópia integral das coletas: os estados `complete`/`passed` dos registros originais descrevem os experimentos realizados, não a presença de todos os seus arquivos neste repositório.

## O que foi mantido

| Caminho | Finalidade |
|---|---|
| `parcial3/queries.json` | Entrada histórica lida por `tests/test_partial4.py`, `scripts/partial4.py` e `scripts/family_evaluation.py`; necessária para separar alvos dos conjuntos anteriores. |
| `parcial4/20261106T224228Z-0ee9d8/` | Resumos da avaliação legada concluída: 110 testes, qualidade, desempenho, contratos, falhas, privilégios e isolamento. |
| `docker-workshop/20261117T141013Z/` | Versões e validação do Compose, idempotência e recuperação do banco. |
| `familiar-v2/20261117T145853231740Z/` | Configuração, consultas, métricas, manifestos, reprodução, mortalidade, genealogia e controles do perfil familiar. Seu `queries.json` também é entrada do benchmark em `scripts/search_extensions.py`. |
| `extensoes-busca/20261123T004240119066Z/` | Coleta atual: 197 testes, 160 positivos adversos, 60 negativas, diagnósticos, demonstrações de nomes e benchmark familiar. |

O conjunto adverso recuperou 109/160 alvos no top-5 (Recall@5 = 68,1%; MRR@20 = 0,595). Das 60 negativas, 49 retornaram candidatos. Esses resultados medem recuperação textual, não identificação. Os resultados históricos de 94/100 no legado e 100/100 no conjunto familiar usam conjuntos distintos e não indicam uma evolução causal do algoritmo.

Foram mantidos os registros HTTP e as amostras de recursos do benchmark familiar para permitir recalcular percentis e conferir os resultados agregados. Foram excluídos do versionamento tentativas incompletas, telemetria bruta, exportações de auditoria dos resets, saídas de terminal, inventários históricos de preservação e gráficos derivados. As cópias existentes permanecem locais; não são requisitos para executar a API. Não há material selecionado da Parcial 2.

## Conferir a integridade

Da raiz do repositório, sem iniciar a PoC:

```bash
python3 evidencias/verificar.py
```

`artifact-hashes.json` lista apenas os arquivos selecionados, com tamanho e SHA-256. O verificador confere sua integridade, recalcula Recall@5/MRR@20 a partir dos diagnósticos e os percentis p50/p95 a partir dos registros HTTP. Não executa novamente os experimentos nem transforma hashes em comprovação de correção científica.

## Reproduzir os experimentos

Instale as dependências e prepare o PostgreSQL conforme o README principal. Use novas execuções, sem tentar retomar estas pastas reduzidas:

```bash
make unit PYTHON=.venv/bin/python
make partial4 PYTHON=.venv/bin/python
make family PYTHON=.venv/bin/python
make extensions PYTHON=.venv/bin/python
```

Consulte os nomes de alvos e as etapas de Docker em `Makefile`, `docs/POPULACAO_FAMILIAR.md` e `docs/EXTENSOES_BUSCA.md`. Os protocolos geram novas coleções completas em diretórios próprios. As novas saídas ficam ignoradas pelo Git até uma seleção explícita; não sobrescreva as medições publicadas. Os scripts históricos `collect_evidence.py`, `experiments.py` e `verify_partial3.py` dependem de coletas antigas e não são o procedimento atual de validação desta seleção.

Dados determinísticos devem repetir contagens e hashes sob a mesma configuração e dependências. Latência, CPU e memória variam com o ambiente. O benchmark preservado é do Linux nativo, com dez mil pessoas, limiar 0,55, cinco requisições/s, dez credenciais, aquecimento de 30 s e três rodadas de 120 s; não é um teste de saturação nem um benchmark Docker.

Os nomes presentes nas consultas e demonstrações são sintéticos. Credenciais não fazem parte desta seleção. Os relatórios e as apresentações são entregues separadamente do código.
