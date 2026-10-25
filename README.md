# Mini-CIC — REF08 / Entrega Parcial 3

Laboratório acadêmico INE5448/UFSC com **dados exclusivamente sintéticos**. API FastAPI e PostgreSQL 17 integram consultas de atos/eventos, busca exata e aproximada, autenticação Bearer por hash, papéis, auditoria, limite por ator, reset de instâncias e observabilidade local.

## Executar no Linux

Referência validada: Linux x86-64 / Ubuntu 22.04, Python 3.10 e PostgreSQL 17.11. As dependências Python ficam na `.venv`; os pacotes oficiais PostgreSQL são verificados por SHA-256 e extraídos em `.deps/`, sem instalação global. O PostgreSQL usa somente socket Unix em diretório privado.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
.venv/bin/python scripts/local_runtime.py prepare
make local-up PYTHON=.venv/bin/python INSTANCIA=a PORTA=8001
make local-demo PYTHON=.venv/bin/python INSTANCIA=a PORTA=8001
make local-test PYTHON=.venv/bin/python INSTANCIA=a PORTA=8001
```

API em `http://127.0.0.1:8001`, documentação interativa em `/docs`. O cliente de demonstração lê os tokens locais sem imprimi-los e salva respostas sanitizadas em `evidencias/parcial3/demo.json`. `/docs` exige informar a credencial para consultar rotas protegidas; evite expor tokens durante uma apresentação.

```bash
# Outra instância com banco, credenciais e processos próprios:
make local-up PYTHON=.venv/bin/python INSTANCIA=b PORTA=8002
# Destrutivo somente para A: exporta auditoria/telemetria e reconstrói o domínio.
make local-reset PYTHON=.venv/bin/python INSTANCIA=a PORTA=8001 CONFIRMAR=a
# Encerra somente a instância nomeada, preservando os dados:
make local-down PYTHON=.venv/bin/python INSTANCIA=b PORTA=8002
make local-down PYTHON=.venv/bin/python INSTANCIA=a PORTA=8001
```

O padrão nativo anterior `INSTANCIA=local` continua disponível. Não execute duas instâncias na mesma porta. A porta é persistida na configuração da instância; reutilize o mesmo valor. Se já existirem credenciais Compose, o transporte nativo utiliza socket privado sem sobrescrever essas credenciais. A inicialização idempotente rejeita uma população diferente: use reset explicitamente para mudar o perfil.

## Dados e busca

Semente 42, Faker `pt_BR`, referência temporal `2026-01-01`. Perfil padrão: mil pessoas, dez serventias, 1.200 atos, 1.300 participações e 1.200 eventos. `TAMANHO=10000` seleciona dez mil pessoas, 12 mil atos, 13 mil participações e 12 mil eventos. Identificadores começam com `SYN-`; não há CPF, documento oficial, contato ou endereço. O gerador não representa uma população real.

A carga valida relacionamentos e cronologia. Seu hash canônico inclui somente o domínio, em JSON UTF-8 ordenado. Repetir a mesma carga não duplica dados; conteúdo divergente é rejeitado. O reset trunca e recarrega em uma transação. Auditoria e telemetria são arquivadas antes do reset.

Busca exata: igualdade do nome após NFKD, remoção de acentos, `casefold` e padronização de espaços. Nomes originais e pessoas homônimas são preservados.

Busca aproximada: `pg_trgm`, GIN para candidatos, `similarity()` para pontuação; desempate por identificador. Limiar configurado por transação, inclusivo, sem arredondamento. Padrão **0,30**; o experimento selecionou **0,55** no desenvolvimento. `LIMIAR=0.55` aplica a configuração ao iniciar a instância. O cliente HTTP não escolhe o limiar. Similaridade textual **não é probabilidade de identidade**. Especificação e protocolo: [docs/BUSCA_APROXIMADA.md](docs/BUSCA_APROXIMADA.md).

## Interfaces e controles

| Operação | Acesso / comportamento |
|---|---|
| `GET /health/live` | Público; processo ativo |
| `GET /health/ready` | Público; disponibilidade do banco |
| `GET /api/v1/atos` | `consulta`; filtros `tipo` e `serventia_id` |
| `GET /api/v1/atos/{ato_id}` | `consulta`; detalhe e participações |
| `GET /api/v1/atos/{ato_id}/eventos` | `consulta`; eventos do ato |
| `GET /api/v1/busca?termo=...&modo=exata` | `consulta`; lista de pessoas e seus atos |
| `GET /api/v1/busca?termo=...&modo=aproximada` | `consulta`; acrescenta `similaridade` |
| `GET /api/v1/auditoria` | Somente `auditoria`; registros operacionais |

Há sete operações OpenAPI; as duas modalidades de busca compartilham uma operação. Paginação: `limit=20`, máximo 50, `offset>=0`, `offset+limit<=1000`. Termo normalizado: 3 a 120 caracteres. Respostas de erro omitem conteúdo interno: 401, 403, 404, 422, 429 e 503, com `X-Request-ID`.

Tokens opacos aleatórios são armazenados em `.secrets/<instancia>/credentials.json`; a API lê apenas hashes em `auth.json`. Arquivos são 0600 e diretório 0700; não os versione nem imprima. Instâncias novas incluem dez atores adicionais de consulta para o ensaio de carga. Configurações anteriores são reutilizadas sem rotação automática.

Depois da autenticação, cada ator pode fazer até **60 requisições em janela móvel de 60 segundos**, compartilhadas entre rotas protegidas. A 61ª retorna 429 e `Retry-After`. Credenciais desconhecidas não ocupam memória no limitador. Recusas de papel contam no limite do ator válido. O limitador é local a **um processo**; reiniciar limpa a janela.

Auditoria registra horário UTC, ator/ desconhecido, rota padronizada, status, duração antes da persistência e IDs de requisição/trace. Não armazena tokens, termos, SQL ou conteúdo do domínio. Também audita recusas e leitura da auditoria; o registro da própria leitura é persistido após preparar sua listagem. Falha em persistir impede liberar dados e retorna 503. O papel `auditoria` não concede acesso ao domínio. A conta do banco da API tem SELECT no domínio e SELECT/INSERT em auditoria, sem UPDATE/DELETE. O administrador local continua capaz de alterar os dados.

OpenTelemetry SDK exporta JSONL local em `runtime/<instancia>/telemetry/`: HTTP, operações de banco sem SQL e métricas de contagem/duração. Amostragem 100%, fila de 2.048 spans, exportação em lote e métricas a cada cinco segundos, arquivos rotativos de 8 MB com três backups. Ao encerrar, `export-status.json` informa falhas e descartes da fila. Telemetria não bloqueia consultas; exportação incompleta invalida a medição afetada. Históricos de instâncias e arquivos de evidência exigem limpeza/retencão pelo operador.

## Reproduzir a avaliação completa

```bash
.venv/bin/python scripts/experiments.py
.venv/bin/python scripts/verify_partial3.py
```

Reserve portas 8001 (A), 8002 (B) e 8003 (avaliação). **O protocolo reconstrói A três vezes**, confirmando seu nome explicitamente; exporta seu histórico antes de cada reset e verifica que B permaneceu inalterada. A população de avaliação deve ser a mesma do manifesto; se já houver outro perfil nessa instância, faça reset explicitamente antes de iniciar o protocolo.

O protocolo prepara 100 consultas de desenvolvimento e 100 reservadas, com alvos distintos, vinte por estrato, mais vinte negativas. Ajusta a grade de limiares de 0,05 a 1,00 somente no desenvolvimento e grava o congelamento antes de medir o conjunto reservado. O limiar não é alterado em resposta ao resultado reservado. Repita o ensaio com as mesmas entradas; mudanças motivadas pelos resultados requerem um novo conjunto reservado identificado.

O benchmark leva aproximadamente sete minutos: aquecimento de 30 segundos, três rodadas de 120 segundos, cinco requisições/s, dez credenciais e metade de cada modalidade. Exatas usam os homônimos fixos de demonstração; aproximadas usam a sequência reservada. Coleta latências HTTP e recursos API/PostgreSQL a cada segundo. PSS é agregado; RSS fica por processo para evitar dupla contagem de memória compartilhada. Exporta contagens, falhas, latências e traces com telemetria ativa. Contadores SDK cumulativos são comparados por diferenças e suas fronteiras de cinco segundos não substituem contagens HTTP exatas.

Os testes de integração requerem um banco PostgreSQL dedicado terminado em `_test`. `local-test` prepara esse banco; não use URL de produção. Falhas do banco e da auditoria são injetadas em testes específicos. O resumo de evidências registra versões, hashes, testes e limitações. [evidencias/parcial3/README.md](evidencias/parcial3/README.md) relaciona os resultados. As evidências da Parcial 2 permanecem preservadas e não são reescritas pelos novos comandos.

## Docker e relatório

```bash
make up EQUIPE=a PORTA=8001
make demo EQUIPE=a PORTA=8001 PYTHON=.venv/bin/python
make down EQUIPE=a
make report
```

Docker Compose mantém dois serviços (Python 3.12 / PostgreSQL 17.11), volumes/redes por projeto, banco sem porta publicada e API somente em loopback. **Não foi validado nesta entrega por falta de permissão no daemon**. Não execute simultaneamente API nativa e Compose na mesma porta. Redis, Collector, interface gráfica e federação não são necessários ao núcleo.

O relatório utiliza o novo template em `Relatorio/main.tex`, bibliografia `ref.bib` e PDF `main.pdf`. Requer LaTeX, `latexmk` e Biber. Toda a pasta `Relatorio/` continua ignorada pelo Git conforme solicitado anteriormente; mantenha cópia dos artefatos ao distribuir a entrega. O limite antigo de três páginas não se aplica ao novo template integral.
