# Evidências da Entrega Parcial 3

Execuções reais de 24/10/2026, Linux local, PostgreSQL 17.11 via socket privado, Python 3.10.12. A árvore de código foi modificada durante esta entrega e não foi publicada por estes comandos. Docker Compose permanece sem validação por falta de permissão no daemon.

## Resultados

- **99 testes aprovados**, sem falhas ou testes ignorados. Uma advertência de depreciação Starlette/HTTPX.
- Sete operações próprias OpenAPI exercitadas (100% das operações, sem equivalência com cobertura de linhas).
- Cem consultas exatas corretas no perfil de dez mil pessoas.
- Limiar de desenvolvimento **0,55**, congelado antes do conjunto reservado: **Recall@5 = 0,96; MRR@20 = 0,877833** em cem positivos. Recall@5 de transposição = 0,80; demais estratos = 1,00.
- Vinte negativas artificiais: nenhuma com candidato. Resultado limitado a esse conjunto, sem estimativa de identificação de pessoas reais.
- Três rodadas de 120 s a aproximadamente cinco requisições/s: 600 por rodada, mais 150 de aquecimento, **1.950 respostas 200**. Pior p95 exata 9,07 ms; aproximada 16,19 ms.
- Telemetria ativa: zero falhas de exportação e zero descartes por fila cheia. Contagens cumulativas SDK por diferenças: 600 por rodada.
- Três resets completos de A: domínio reconstruído com contagens/hash iguais; domínio e arquivo de autenticação de B preservados. Credenciais cruzadas: 401.
- Sondagens com a conta da API: leitura permitida; escrita no domínio e alteração/exclusão da auditoria recusadas.
- Limite em HTTP real: 60 consultas aceitas; a 61ª recebeu 429 e `Retry-After`.
- Hashes dos arquivos anteriores preservados, incluindo `evidencias/parcial2/demo.json` já alterado no início da tarefa. Nenhum segredo encontrado na varredura das evidências.

## Reprodução

```bash
.venv/bin/python scripts/local_runtime.py prepare
.venv/bin/python scripts/experiments.py
.venv/bin/python scripts/verify_partial3.py
```

Reserve portas 8001/8002/8003. O protocolo confirma explicitamente três resets da instância A; não use essa instância para dados que pretenda manter. Seus registros operacionais são arquivados antes do reset. Para repetir apenas a verificação HTTP de quota, reinicie primeiro A ou aguarde uma janela inteira de 60 s: o teste exige janela vazia. O conjunto reservado é congelado; repetições não autorizam recalibrar a partir desses resultados.

A coleta sofreu uma interrupção no primeiro comando de reset por importação ausente do pacote local. `reset-a-initial-failure.txt` preserva a saída. Após correção, `experiments.py --stage finish` retomou apenas isolamento, privilégios e testes, mantendo o ajuste e as rodadas já medidos. A coluna de horário bruto do benchmark foi renomeada de `start_ns` para `finished_ns` porque é capturada após a resposta; valores e latências não foram alterados. O esclarecimento fica em `benchmark-raw.metadata.json`.

## Artefatos

| Arquivo | Conteúdo |
|---|---|
| `environment.json`, `source-hashes.json` | Ambiente, versões, revisão base e hashes do código entregue |
| `manifest-10000.json` | Geração e hash do perfil de avaliação |
| `queries.json`, `freeze.json` | Consultas, alvos e congelamento antes da avaliação reservada |
| `development-grid.json/csv` | Ajuste exclusivamente no desenvolvimento |
| `quality.json`, `quality-raw.json`, `quality.csv` | Resultados agregados e posições por alvo |
| `benchmark.json`, `benchmark-raw.json`, `benchmark.csv` | Latências HTTP, estados, rodadas e vazão |
| `resources.json/csv` | CPU/RSS/PSS dos processos API e PostgreSQL |
| `telemetry.json`, `trace-example.json`, `metric-examples.json` | Exportação, correlação e diferenças dos contadores |
| `pytest.xml`, `pytest.txt`, `test-command.txt` | Testes executados e advertência |
| `demo.json`, `rate-http.json` | Demonstração HTTP sanitizada e limite real |
| `isolation.json`, `resets/` | Contagens/hashes A/B e históricos arquivados |
| `privileges.json` | Privilégios reais da conta usada pela API |
| `acceptance.json` | Verificações de aceitação e rastreabilidade |
| `preservacao-inicial.json`, `preservacao-final.json` | Preservação das evidências e plano anteriores |
| `report-validation.json`, `report-build.txt` | Compilação, extração e revisão visual do relatório |
| `artifact-hashes.json` | Integridade dos artefatos públicos desta parcial |

## Limites de interpretação

As latências correspondem a um cliente e servidores no mesmo computador. As exatas repetem os homônimos fixos; as aproximadas usam a sequência reservada. A carga é baixa e não representa produção. A medição de recursos usa PSS agregado para reduzir dupla contagem de memória compartilhada; RSS permanece por processo. CPU é percentual de um núcleo, sem interpretar a primeira amostra por PID. Contadores OpenTelemetry são cumulativos e a fronteira de exportação é de cinco segundos; não se somam snapshots. A contagem HTTP é a referência exata.

Falhas do banco e da auditoria são injetadas nos testes, não desligamentos físicos durante a carga. Não há avaliação de segurança contra administrador local, limitação distribuída, inviolabilidade da auditoria, representatividade populacional ou resolução automática de identidade. As metas atingidas neste cenário não removem essas limitações.
