# REF08 — Consolidação da Parcial 4

O objetivo desta etapa é tornar a execução verificável de ponta a ponta, mantendo a busca por trigramas e o normalizador. O perfil de demonstração/avaliação utiliza 0,55; desenvolvimento genérico conserva 0,30. Nenhum ajuste foi feito após observar o conjunto reservado novo.

## Fluxo

1. A CLI cria instâncias próprias, aplica migrações e carga validada/idempotente.
2. A prontidão verifica extensão, colunas e permissões efetivas da conta da API, incluindo SELECT e INSERT de auditoria separadamente.
3. Cada consulta autentica, limita frequência, autoriza o papel e executa SQL parametrizado.
4. A auditoria é persistida antes de liberar dados; falha de persistência bloqueia a resposta com 503.
5. Spans e métricas são exportados localmente, sem termos, tokens ou SQL. Exportação incompleta não bloqueia a consulta, mas invalida a medição afetada.
6. Reset nomeado arquiva registros operacionais, reconstrói o domínio transacionalmente e preserva a outra instância.

A API mantém sete operações e acrescenta somente o cabeçalho de identidade `X-MiniCIC-Instance`. A identificação é metadado de laboratório, não um mecanismo de autenticação do servidor contra um adversário que controla a máquina.

## Cenários executáveis

| Cenário | Verificação |
|---|---|
| Banco realmente parado em `p4falha` | `/health/live` 200; prontidão e operações autenticadas 503; acesso sem credencial continua recusado |
| Banco reiniciado | Prontidão e consulta recuperadas em até 30 s após o retorno do comando de inicialização; API mantém PID |
| INSERT de auditoria revogado | Prontidão 503; nenhuma resposta com dados é liberada |
| Permissão restaurada | Atendimento e domínio preservados |
| Coluna de auditoria ausente | Teste no banco dedicado identifica esquema incompleto e restaura a coluna |
| Porta ocupada | Inicialização recusada sem encerrar processo externo |
| Código/configuração/autenticação alterados | Fingerprint detecta mudança; configuração e autenticação provocam reinício real no laboratório |
| Quota de consulta/auditoria | 60 aceitações por ator; 429 nas cinco operações protegidas; recuperação após espera de `Retry-After` |
| Reset com população inválida | Rollback da transação preserva o domínio |
| Reset A/B | Três ciclos com B recebendo HTTP, dados/credenciais preservados e tokens cruzados recusados |
| Falha do exportador | Injeção controlada em teste: consulta continua, coleta fica identificada como falha |

A falha do banco e a perda de permissão são reais. Falha de exportação e população inválida são controladas nos testes. Nenhuma dessas experiências é alegada como ensaio de desastre ou disponibilidade produtiva.

## Qualidade e carga

Os cem casos de desenvolvimento e cem reservados da Parcial 3 são regressão. O conjunto novo, semente 404, possui cem alvos distintos dos anteriores e cinco estratos iguais. Nome original, alvo, perturbação e caso resolvido somente pela normalização são registrados. Vinte negativas artificiais são avaliadas separadamente.

Recall@5 conta o alvo nas cinco primeiras posições; MRR@20 usa o inverso da posição até vinte, ou zero quando ausente. A métrica se refere a um alvo por consulta, não à resolução de identidade. Os conjuntos e a configuração são congelados antes da primeira avaliação; uma repetição do mesmo conjunto é reprodução, não outro conjunto independente.

A carga diversifica cem consultas exatas e suas variantes aproximadas, em 5 req/s, dez credenciais, aquecimento de 30 s e três rodadas de 120 s. Os resultados são separados por rodada/modalidade. Estados não 200 permanecem nos registros. Memória ausente é `null`; CPU inicial por PID também, sem imputação de zero. PSS é agregado, RSS mantido por processo; carga média do host e memória disponível acompanham a amostragem. As fronteiras de cinco segundos da exportação não coincidem exatamente com as rodadas HTTP.

## Rastreabilidade

Cada execução cria um diretório novo, registra hashes de código/configuração/entradas e etapas. Só é completa após testes, falhas, avaliação, limpeza, preservação e verificação de segredos. Diretórios completos não são reutilizados. Retomada explícita exige o mesmo código/configuração e preserva logs de comandos anteriores. Uma trava de processo impede concorrência no mesmo checkout.

O algoritmo, normalizador e limiar permaneceram fixos. Uma tentativa preliminar foi interrompida durante a carga para completar rastreabilidade e verificações operacionais; seu estado permanece incompleto. O mesmo conjunto novo já observado foi repetido, sem ajuste ou substituição de casos, na execução definitiva.

O relatório aponta a execução definitiva. Não confunda diretórios de testes unitários temporários ou tentativas incompletas com os resultados aceitos.

## Pendências

Concluir a revisão acadêmica, ensaiar a apresentação e validar Compose quando houver acesso ao daemon. Redis opcional, federação, modelos treinados, proteção contra administrador, retenção formal e limitador compartilhado não fazem parte do núcleo consolidado. Não há apontamento histórico suficiente para afirmar horas realizadas ou saldo das 56 horas originalmente planejadas.
