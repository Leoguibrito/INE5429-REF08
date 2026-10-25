# Busca aproximada — contrato e protocolo de avaliação

**Evolução:** na Parcial 2 a modalidade estava apenas especificada e retornava 422. Na Parcial 3 está implementada, com resultados reais em `evidencias/parcial3/`. O texto abaixo preserva os critérios experimentais definidos previamente; seus verbos de planejamento descrevem esse protocolo. O padrão de desenvolvimento permanece 0,30; o ajuste escolheu 0,55 para a avaliação congelada.

## Contrato e normalização

A operação futura será `GET /api/v1/busca?termo=...&modo=aproximada`. O termo terá entre três e 120 caracteres após normalização. O normalizador comum já implementado em `minicic/normalization.py` emprega NFKD, remoção de caracteres combinantes, `casefold`, remoção de espaços nas extremidades e redução de espaços consecutivos. A carga e a consulta usarão a mesma função; nomes originais serão preservados. Não haverá reordenação de palavras, equivalência fonética, expansão de apelidos ou fusão de pessoas.

Cada item terá `pessoa_id`, `nome`, `ato_ids` ordenados e, no modo aproximado, a pontuação textual `similaridade`. Pessoas homônimas continuarão distintas. O score não será probabilidade de identidade nem justificativa para vinculação automática de registros.

`limit` terá padrão 20, máximo 50; `offset` será não negativo. A combinação `offset + limit > 1000` será rejeitada com 422, como no protótipo atual. A paginação será aplicada depois da ordenação global dos candidatos. Consulta válida sem candidato retornará `items=[]` com 200.

## Candidatos, índice e ordenação

PostgreSQL 17 com extensão `pg_trgm` será responsável pela similaridade do nome completo normalizado. Um índice `GIN (nome_normalizado gin_trgm_ops)` apoiará o filtro `%`; a pontuação será `similarity(nome_normalizado, :termo)`. Os parâmetros serão vinculados, sem interpolação de entradas em SQL. A ordenação será por pontuação decrescente e `pessoa_id` crescente, sem arredondar antes de filtrar ou ordenar. Cada pessoa aparecerá uma vez e seus atos serão reunidos separadamente.

GIN apoia o filtro por similaridade; não se presumirá que acelere diretamente `ORDER BY <-> LIMIT`. A documentação associa a ordenação por distância a GiST. Ver [documentação PostgreSQL 17](https://www.postgresql.org/docs/17/pgtrgm.html).

O limiar inicial será **0,30**, com aceitação inclusiva `similaridade >= limiar`. Dentro da transação de cada consulta será utilizado `set_config('pg_trgm.similarity_threshold', :limiar, true)`, para não deixar a configuração na conexão reutilizada pelo pool. O cliente não escolherá o limiar. Ver [set_config](https://www.postgresql.org/docs/17/functions-admin.html#FUNCTIONS-ADMIN-SET).

A documentação descreve `%` como “greater than”, mas o código oficial compara inclusivamente. A versão fixada deverá ter testes com valores abaixo, acima e exatamente no limiar; qualquer divergência impedirá declarar o contrato validado. Ver [implementação oficial de similarity_op](https://github.com/postgres/postgres/blob/REL_17_STABLE/contrib/pg_trgm/trgm_op.c). A configuração será aplicada no banco com a mesma representação numérica usada pelo operador, sem comparação com valores arredondados para apresentação.

## Conjuntos e ajuste

Antes dos experimentos serão preparados conjuntos separados de desenvolvimento e avaliação, com sementes próprias e manifestos contendo consultas, pessoa-alvo, tipo de perturbação e hashes. A identidade-alvo será conhecida por geração; nenhuma base produtiva será usada.

O desenvolvimento avaliará a grade **0,05; 0,10; …; 1,00**, incluindo o ponto inicial 0,30. Escolherá o maior limiar com Recall@5 de pelo menos 0,90. Se nenhum alcançar a meta, escolherá pelo maior Recall@5, depois maior MRR@20 e, persistindo empate, maior limiar. A falha da meta será registrada. A grade e os conjuntos não serão ampliados em resposta a resultados reservados.

Antes da avaliação reservada serão congelados normalizador, limiar escolhido, versão de PostgreSQL/pg_trgm, versões do gerador e bibliotecas, configuração e hashes dos conjuntos. Mudanças motivadas pela avaliação final exigirão um novo conjunto reservado e nova rodada identificada.

## Métricas e casos especiais

A avaliação reservada conterá **pelo menos cem consultas positivas**, estratificadas entre retirada de acentos, troca/inserção/remoção de caracteres, transposição e variação de espaços. As consultas serão executadas com `limit=20&offset=0`.

- **Recall@5:** fração de consultas cujo ID-alvo aparece entre as cinco primeiras posições. A meta experimental será **>= 0,90**.
- **MRR@20:** média de `1/posição` do ID-alvo nas vinte primeiras posições, com zero quando ausente. Não haverá meta adicional de aprovação para MRR.
- **Homônimos:** serão examinados separadamente. Recuperar outro homônimo não substituirá o alvo conhecido na métrica, e não demonstrará erro ou acerto inequívoco de identidade fora do desenho experimental.
- **Negativos:** consultas sem pessoa-alvo presente ficarão fora dos denominadores anteriores. Será registrada a proporção que retorna pelo menos um candidato, as pontuações e exemplos sintéticos. Nenhum limite de aprovação será inventado para esse grupo.

Serão reportados os tamanhos e resultados de cada estrato. Retirada de acentos e variações de espaços podem ser resolvidas pelo normalizador, portanto não serão apresentadas isoladamente como evidência de robustez a erros de digitação. A avaliação final usará o perfil de dez mil pessoas previsto no planejamento; dados e resultados não serão generalizados ao Registro Civil real.

## Testes previstos para implementar a modalidade

Validar normalização comum; limites de entrada; filtro e fronteira do limiar; configuração transacional sem vazamento entre conexões; ordenação e desempate; paginação; ausência de duplicação por participação em vários atos; homônimos; negativos; métricas calculadas a partir de posições conhecidas; e congelamento dos conjuntos. Esses testes não tinham sido executados na Parcial 2; a Parcial 3 acrescenta testes PostgreSQL e avaliação reservada. As métricas do novo incremento estão documentadas nas evidências, sem alteração retroativa dos resultados anteriores.
