# Evidências executadas — Entrega Parcial 2

Execução local em Linux x86-64, Python 3.10.12 e PostgreSQL 17.11, com banco real via socket Unix privado e API em loopback. A configuração Docker Compose passou pela validação sintática, mas containers não foram executados por falta de acesso ao daemon.

| Arquivo | Evidência |
|---|---|
| `resultados.json` | Versões, contagens, permissões do leitor, 86 testes aprovados (40 dados/normalização + 46 API/persistência), 12 requisições HTTP e pendências. |
| `pytest.txt` / `pytest.xml` | Saída e resultados de todos os testes, sem testes pulados; um aviso de depreciação do adaptador TestClient/HTTPX. |
| `demo.json` | Requisições reais de saúde, consulta, busca exata com homônimos, eventos e respostas 401/403/404/422. Tokens e termo dos parâmetros são omitidos. As respostas apresentam apenas dados sintéticos. |
| `manifesto.json` | Semente 42, referência 2026-01-01, versões, mil pessoas, dez serventias, 1.200 atos, 1.300 participações, 1.200 eventos e SHA-256 canônico. |
| `reproducibilidade.json` | Três gerações com hashes iguais, comparados ao conteúdo de domínio lido do PostgreSQL. Não são ciclos de reset. |
| `postgresql-packages.json` | URLs oficiais PGDG, versões fixadas e SHA-256 dos três pacotes extraídos localmente. |
| `minimizacao.json` | Verificação de ausência de credenciais nas evidências/logs e ausência do termo de busca no log da API; acesso ao domínio por SELECT. |
| `preservacao.json` | Comparação com hashes registrados antes da implementação; plano e relatórios anteriores preservados. |

O caso de indisponibilidade injeta uma falha controlada na conexão SQLAlchemy e verifica 503, resposta minimizada e recuperação. Não houve desligamento físico do banco nesse teste. A demonstração HTTP contém 12 requisições e não inclui essa falha injetada.

O hash observado foi `1928a50971a2b3ef0f8201631325c26e928be0c4deea17420843a7f30acc8974`.

Reprodução: siga o backend local documentado no README do projeto, execute `local-test`, `local-demo` e `scripts/collect_evidence.py` com a API e o banco ativos. Os timestamps operacionais e request IDs variarão; o hash dos dados permanece igual para o mesmo perfil/versões. As bibliotecas estão fixadas em `requirements.lock`.

Busca aproximada, Recall@5, MRR@20, benchmark, telemetria, auditoria e reset A/B continuam pendentes. A documentação dos critérios futuros não constitui evidência de execução dessas funcionalidades.
