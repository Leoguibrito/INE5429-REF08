# Plano de implementação da REF-08 — Mini-CIC

**Disciplina:** INE5448 — Universidade Federal de Santa Catarina (UFSC)  
**Professor:** Ricardo Custódio  
**Autor:** Leonardo Guimarães de Melo Brito  
**Ano:** 2026  
**Duração:** oito semanas, com trabalho individual e 56 horas planejadas.

Este documento descreve trabalho futuro, sem apresentar serviços, testes, integrações ou resultados como realizados. A entrega documental compreenderá este planejamento e sua síntese em `Relatorio/relatorio-ref08.tex`, compilada em um PDF de exatamente duas páginas.

## 1. Problema, fundamento e objetivos

A REF-08 propõe uma réplica funcional e reduzida de uma arquitetura de consulta registral para que a turma desenvolva e integre PoCs sem depender de infraestrutura produtiva nem de bases cuja origem e proteção sejam desconhecidas. O catálogo estabelece consultas, população sintética, autenticação, autorização, auditoria, isolamento, observabilidade e reset como capacidades centrais; também permite recortes compatíveis com a disciplina. A fundamentação será a descrição da REF-08 nas páginas numeradas 14–15 e as orientações gerais das páginas 2–3 de [propostas_pocs_INE5448.pdf](propostas_pocs_INE5448.pdf).

O objetivo geral será construir um laboratório local reproduzível, inicializável por um comando, para experimentar consultas e integrações com dados fictícios. O Mini-CIC será uma réplica didática reduzida, sem reproduzir regras registrais completas ou garantias de infraestrutura produtiva.

Os objetivos específicos serão:

1. Definir contratos de dados e de API para pessoas, serventias fictícias, atos de nascimento, casamento e óbito, com eventos relacionados.
2. Gerar e carregar bases sintéticas com relações coerentes e verdade de referência para avaliação.
3. Oferecer consulta de atos e busca exata/aproximada com respostas paginadas e documentadas.
4. Aplicar autenticação, autorização por papéis, auditoria e limites de consulta.
5. Demonstrar duas instâncias independentes, com dados, redes e credenciais próprios, além de reset reproduzível.
6. Medir contratos, qualidade da busca, segurança, reprodutibilidade, latência e consumo de recursos, incluindo coleta local de métricas e rastros com OpenTelemetry e um cliente de integração.

O núcleo terá dois serviços permanentes: API e PostgreSQL 17. OpenTelemetry fará parte da aplicação para coleta de dados operacionais, sem exigir um serviço de coleta separado. Redis será uma opção desativada por padrão para armazenar os contadores de limite de consultas, acrescentando um terceiro serviço somente quando habilitado. Prometheus e Grafana serão extensões opcionais, fora do ambiente padrão, do cronograma obrigatório e dos critérios de aceitação do núcleo. Interface gráfica, federação distribuída, treinamento de modelos, Keycloak, OPA, OpenSearch, MinIO e Kubernetes permanecerão como extensões.

## 2. Requisitos e arquitetura planejada

### 2.1. Tecnologias e organização

| Componente | Tecnologia | Emprego previsto |
|---|---|---|
| API e contratos | Python, FastAPI e Pydantic [2] | Rotas REST, validação de entradas/saídas e documentação OpenAPI. |
| Persistência | PostgreSQL 17, SQLAlchemy e Alembic | Modelo relacional, consultas parametrizadas e migrações versionadas. |
| Busca | B-tree e extensão `pg_trgm`, com GIN [3] | Igualdade em campos normalizados e candidatos por similaridade de trigramas. |
| Ambiente | Docker Compose [4] | API, banco, rede, volume e configuração por equipe. |
| Dados | Faker e regras próprias em Python [5] | Populações fictícias, relações temporais e cenários de referência. |
| Verificação | pytest e HTTPX | Testes de contrato, segurança, integração e cliente demonstrativo. |
| Telemetria obrigatória | OpenTelemetry SDK e instrumentação de FastAPI e SQLAlchemy [6] | Métricas de requisições e rastros de execução, com exportação local minimizada. |
| Limitação de consultas opcional | Redis e cliente Python redis-py [7] | Contadores temporários por ator; perfil Compose desativado por padrão. |
| Monitoramento opcional, fora do núcleo | Prometheus e Grafana | Possível evolução para consultas históricas e painéis; não serão dependências da coleta local nem da entrega de oito semanas. |

Dependências e imagens serão fixadas em versões explícitas, registradas no README. O Faker terá versão completa fixada: a mesma semente, isoladamente, não assegura reprodução entre versões diferentes [5].

O fluxo será cliente → autenticação/autorização → validação/limites → consulta parametrizada → banco → resposta paginada. A API auditará o resultado, sem copiar o conteúdo retornado. Geração, migrações, carga e reset serão comandos locais do operador, reutilizando a imagem da aplicação sem serviço permanente adicional.

OpenTelemetry observará a API e o acesso ao PostgreSQL. As métricas e os rastros serão exportados em JSON local para análise dos experimentos, sem envio a serviços externos. Redis, quando habilitado, participará apenas da verificação de frequência; os registros, eventos e a auditoria continuarão no PostgreSQL. Os contratos REST serão os mesmos com Redis habilitado ou desabilitado.

### 2.2. Modelo de dados

O esquema relacional conterá pessoas, serventias fictícias, atos, participação de pessoas nos atos e eventos vinculados aos atos. O tipo de ato distinguirá nascimento, casamento e óbito; os campos específicos e as participações serão validados conforme o tipo. Chaves estrangeiras impedirão referências inexistentes. Datas de eventos serão datas sintéticas do domínio, separadas dos horários operacionais da aplicação.

Os identificadores usarão um domínio explicitamente fictício, como `SYN-PESSOA-000001` e `SYN-ATO-000001`. A tabela de eventos armazenará identificador, ato relacionado, tipo, data e descrição sintética controlada. Ela apoiará consultas e experimentação; não haverá reconstrução de estado por event sourcing, publicação em broker ou processamento distribuído de eventos.

A auditoria será separada dos eventos registrais. O usuário do banco empregado pela API terá leitura sobre os dados de domínio e somente as permissões necessárias para registrar e consultar auditoria. Migrações e operações administrativas usarão credenciais próprias. O esquema preservará nomes originais e uma representação normalizada para busca, produzida pela mesma função utilizada na consulta.

### 2.3. Contratos de consulta

As interfaces abaixo serão contratos planejados, não endpoints atualmente disponíveis:

| Operação | Acesso | Comportamento previsto |
|---|---|---|
| `GET /api/v1/atos` | Consulta | Listar atos, com filtros por tipo e serventia fictícia. |
| `GET /api/v1/atos/{ato_id}` | Consulta | Consultar um ato e suas participações. |
| `GET /api/v1/busca` | Consulta | Buscar pessoas por nome, selecionando modo exato ou aproximado; retornar identificadores para acesso aos atos. |
| `GET /api/v1/atos/{ato_id}/eventos` | Consulta | Listar os eventos relacionados ao ato informado. |
| `GET /api/v1/auditoria` | Auditoria | Consultar registros operacionais minimizados, com paginação. |
| `GET /health/live` e `GET /health/ready` | Sem dados de domínio | Informar processo ativo e prontidão do banco, respectivamente. |

Os papéis serão explícitos: `consulta` permitirá as quatro operações de domínio; `auditoria` permitirá a leitura dos registros de auditoria. Um ator poderá receber ambos, mas o papel de auditoria não concederá consulta automaticamente. A documentação OpenAPI descreverá esquemas, filtros, autorização, exemplos sintéticos e códigos de resposta.

As listagens usarão `limit=20` por padrão, máximo de 50, e `offset` não negativo. A navegação ficará limitada aos primeiros mil resultados por combinação de consulta, impedindo paginação além dessa janela. Listagens gerais ordenarão por identificador; busca aproximada ordenará por similaridade decrescente e identificador como desempate. Alterar filtros ou credenciais poderá contornar uma janela isolada: esse mecanismo reduzirá a facilidade de extração, sem prometer impedir toda enumeração.

A busca aceitará `termo` de três a 120 caracteres e `modo=exata|aproximada`. A normalização padronizará caixa, espaços e acentos, preservando o nome original na resposta. Igualdade será igualdade do nome normalizado; homônimos poderão produzir vários candidatos. A busca aproximada utilizará similaridade de trigramas e índice GIN. O limiar inicial será 0,30 e poderá ser ajustado somente com o conjunto de desenvolvimento, ficando congelado antes da avaliação. A pontuação será similaridade textual, nunca probabilidade de identidade.

Respostas de lista conterão itens e parâmetros de paginação. Consulta válida sem correspondência retornará lista vazia; identificador inexistente em consulta individual retornará 404. Credencial ausente/inválida produzirá 401; papel insuficiente, 403; entrada inválida, 422; excesso de frequência, 429, com indicação de espera; indisponibilidade do banco, 503. Falhas internas não exporão SQL, credenciais ou rastros de execução. O identificador da requisição relacionará resposta e logs.

**Exemplo planejado de chamada e resposta:** os valores abaixo ilustram o contrato futuro, sem representar execução já realizada. A variável `MINICIC_TOKEN` será preenchida localmente, sem credencial literal no documento.

```bash
curl --get 'http://127.0.0.1:8001/api/v1/busca' \
  --header "Authorization: Bearer ${MINICIC_TOKEN}" \
  --data-urlencode 'termo=Pessoa Exemplo Sintética' \
  --data-urlencode 'modo=exata' \
  --data-urlencode 'limit=20'
```

```json
{
  "items": [
    {
      "pessoa_id": "SYN-PESSOA-000001",
      "nome": "Pessoa Exemplo Sintética",
      "ato_ids": ["SYN-ATO-000001"]
    }
  ],
  "limit": 20,
  "offset": 0
}
```

O cliente usará `ato_ids` para consultar `GET /api/v1/atos/SYN-ATO-000001`. Sem credencial válida, o contrato preverá status 401 e corpo minimizado, por exemplo:

```json
{
  "error": "credencial_invalida",
  "request_id": "exemplo-requisicao-001"
}
```

### 2.4. Inicialização, isolamento e reset

Será fornecido um comando de entrada, como `make up EQUIPE=a PORTA=8001`, responsável por validar configuração, preparar credenciais locais quando ausentes, inicializar serviços, aplicar migrações e carregar a base inicial. O comando deverá poder ser repetido sem duplicar dados. As instruções distinguirão requisitos prévios de instalação da inicialização efetiva do laboratório.

Cada equipe será um projeto Compose, por exemplo `minicic-a` e `minicic-b`, com redes, volumes, usuários de banco e tokens exclusivos. Os recursos não terão nomes globais que provoquem compartilhamento acidental. O PostgreSQL não publicará portas no host; cada API publicará uma porta diferente vinculada a `127.0.0.1`. A independência será demonstrada no mesmo computador, sem oferecer isolamento contra seu administrador ou contra quem controla o daemon Docker.

Um comando local `make reset EQUIPE=a` confirmará a instância-alvo, interromperá seu atendimento durante a operação, recriará os dados previstos e verificará o manifesto. Não excluirá volumes por padrões globais nem afetará outras equipes. O reset removerá a auditoria da instância; as evidências necessárias serão exportadas antes dele. O material de apresentação explicará que reset é destrutivo para o estado daquele laboratório.

O perfil Compose `redis` será acionado explicitamente pelo comando planejado `make up EQUIPE=a PORTA=8001 REDIS=1`; sua ausência manterá o limitador em memória. O comando configurará conjuntamente o perfil e o backend do limitador, evitando configurações divergentes. Cada equipe terá seu próprio Redis, sem porta publicada, com credencial de laboratório e estado temporário. A inicialização e o reset considerarão o perfil selecionado, e limparão apenas os contadores da instância correspondente. A aplicação deverá funcionar integralmente sem instalar ou iniciar Redis. O mecanismo de perfis é documentado pelo Docker [8].

## 3. Metodologia de escolha e preparação dos dados

### 3.1. Alternativas e decisão inicial

A REF-08 sugere população proveniente do Laboratório de Dados Sintéticos. A APP-05 do catálogo, nas páginas numeradas 34–36, será considerada como possível fornecedora, sem pressupor sua disponibilidade, qualidade comprovada ou integração já realizada.

| Critério | Base da APP-05 | Geração local com Faker |
|---|---|---|
| Origem e uso | Solicitar manifesto de geração, restrições e condições de compartilhamento. | Documentar código, configuração e origem exclusivamente procedural. |
| Compatibilidade | Verificar campos, identificadores, tipos de atos e necessidade de adaptação. | Gerar diretamente no contrato mínimo da REF-08. |
| Cobertura e consistência | Conferir casos normais/adversariais, relações e verdade de referência. | Construir regras e cenários deliberados, registrando suas limitações. |
| Reprodutibilidade | Exigir versões, sementes ou artefato imutável verificável. | Fixar versões, semente e hash do conteúdo gerado. |
| Dependência temporal | Dependerá da disponibilidade e do contrato de outra PoC. | Permitirá execução individual desde a segunda semana. |

O padrão será o gerador local. Uma base externa somente será aceita depois de passar pelos mesmos controles de origem, estrutura, identificadores, consistência e reprodução. Na ausência de evidências suficientes, o laboratório permanecerá com a geração local. Uma integração opcional não atrasará o cronograma nem substituirá silenciosamente a base de avaliação.

### 3.2. Populações e cenários

Serão preparados dois perfis: mil pessoas para desenvolvimento e dez mil pessoas para avaliação. Quantidades de serventias, atos e eventos serão contabilizadas separadamente, pois uma pessoa poderá participar de vários atos e um ato poderá envolver várias pessoas. A configuração registrará a proporção de cada tipo e as regras para distribuição temporal.

O gerador usará Faker com configuração de idioma português brasileiro e provedores próprios para identificadores e relações. Não serão gerados CPF, documentos oficiais ou contatos válidos. Contatos serão omitidos; todos os identificadores serão sintéticos. Nomes fictícios podem coincidir casualmente com nomes existentes, portanto a documentação não afirmará ausência matemática de qualquer coincidência com pessoas reais. Nenhum dado produtivo será importado para “completar” a população.

As regras assegurarão nascimento anterior a casamento e óbito quando presentes, participações válidas e eventos relacionados a atos existentes. O conjunto válido incluirá homônimos, nomes compostos, acentos e variantes de escrita. Erros de digitação para busca serão aplicados às consultas, mantendo a identificação da pessoa de referência. Exemplos estruturais inválidos e entradas adversariais formarão fixtures de teste separadas da população coerente.

Um conjunto de desenvolvimento será usado para ajustar normalização e limiar. Um conjunto reservado conterá pelo menos cem consultas aproximadas, estratificadas entre remoção de acentos, troca/inserção/remoção de caracteres, transposição e variações de espaços. Seus alvos serão conhecidos, e seus resultados não serão utilizados para reajustar a busca depois da medição final. Consultas sem correspondência e casos de homônimos serão identificados e analisados separadamente.

### 3.3. Manifesto e reprodução

Cada população terá manifesto com tamanho, sementes independentes para dados e consultas, versão do gerador, versões das bibliotecas, configuração, contagens por tabela e SHA-256 do conteúdo canônico. A representação canônica ordenará tabelas e linhas por identificadores estáveis, padronizará datas e valores nulos e serializará em UTF-8 com ordenação definida das chaves.

O hash incluirá dados e datas sintéticos do domínio, mas excluirá credenciais, auditoria e timestamps de execução. Arquivos de exportação não dependerão da ordem física do banco. O mesmo perfil deverá produzir contagens e hashes idênticos em três ciclos completos de carga/reset. Validações de chaves, cronologia e identificadores antecederão a carga; qualquer falha interromperá a liberação daquela base.

## 4. Segurança, observabilidade e inteligência artificial

### 4.1. Controles e limites

Cada ator receberá credencial Bearer opaca, aleatória e específica da instância. O servidor verificará seu hash com comparação em tempo constante. Segredos ficarão fora do controle de versão; não serão reutilizadas credenciais pessoais ou produtivas. Tokens não aparecerão em URLs, exemplos preenchidos, erros ou logs. O cliente lerá a credencial de configuração local protegida.

| Ameaça ou falha | Controle planejado | Limitação a registrar |
|---|---|---|
| Consulta sem autorização | Validação de token e papel em todas as rotas protegidas. | Não haverá provedor corporativo de identidade. |
| Injeção ou entrada malformada | Consultas parametrizadas, tipos e limites de entrada. | Validação não dispensará testes adversariais. |
| Varredura e extração em massa | Paginação, janela de mil resultados e frequência limitada. | Mudanças de filtro e múltiplas credenciais ainda poderão ampliar a coleta. |
| Vazamento de segredo ou conteúdo | Exclusão de tokens, termos de busca e registros dos logs. | Operador do host terá acesso privilegiado ao laboratório. |
| Interferência entre equipes | Projetos, redes, volumes e credenciais independentes. | Containerização não será barreira contra o administrador do host. |
| Perda de evidências no reset | Exportação prévia e seleção explícita da instância. | Auditoria local não será imutável nem externa. |

O limitador permitirá até 60 consultas por minuto por credencial, compartilhadas entre rotas protegidas, em uma janela móvel de 60 segundos. Credenciais inválidas não criarão entradas ilimitadas no estado do limitador; tentativas de autenticação serão acompanhadas nos registros de falha. A API terá um único processo. No modo padrão, os contadores ficarão em memória e serão apagados ao reiniciar a API.

Na opção Redis, o limitador preservará a mesma janela e o mesmo limite, usando uma operação atômica para expirar entradas antigas, verificar a contagem e registrar a consulta. As chaves usarão identificadores internos de ator e de instância, nunca tokens, com expiração após a janela. Reiniciar apenas a API preservará os contadores enquanto o Redis permanecer ativo; reiniciar o Redis sem persistência poderá apagá-los. Se o backend Redis selecionado ficar indisponível, as rotas protegidas retornarão 503, sem mudar automaticamente para memória nem liberar consultas sem limite. A prontidão verificará essa dependência somente no perfil habilitado. Armazenar o estado em Redis não implicará ampliar o MVP para múltiplos processos ou criar cache de registros.

A exposição permanecerá no loopback. O uso em servidor acessível por outras máquinas exigiria planejamento adicional de transporte protegido, fronteira de rede e operação, fora da configuração mínima escolhida.

### 4.2. Auditoria e coleta com OpenTelemetry

Cada operação protegida registrará ator ou indicação de desconhecido, operação, resultado/código de resposta, duração e identificador da requisição. A auditoria incluirá acessos aceitos e recusados. Não armazenará tokens, nomes pesquisados, parâmetros sensíveis nem cópias dos atos. A rota de auditoria também será auditada; os eventos existentes serão lidos com ordenação estável, sem depender de o acesso atual já aparecer na mesma resposta.

O MVP incluirá OpenTelemetry SDK, instrumentação de FastAPI e SQLAlchemy, logs estruturados e a tabela de auditoria. Os endpoints de saúde distinguirão processo ativo de prontidão das dependências selecionadas, sem revelar configuração. A telemetria fornecerá evidências de desempenho e diagnóstico; a auditoria manterá sua função de registrar acessos aceitos e recusados.

A coleta abrangerá contadores de requisições por rota, método e código de resposta, histogramas de duração HTTP e rastros com os tempos da requisição e das operações de banco. Cada rastro conterá trechos de execução, chamados spans, ligados por um `trace_id`; esse identificador permitirá correlação com logs. Os atributos de métricas terão poucos valores possíveis: rota parametrizada, método, código, modo de busca e instância. Identificadores de pessoas, atores, requisições e rastros não serão rótulos de métricas.

O SDK exportará métricas a cada cinco segundos e spans em lotes, em JSON na saída local do processo, com captura por execução em arquivos de evidências. A serialização dos exportadores permitirá somente campos operacionais definidos; nomes de spans e atributos serão normalizados antes da escrita. Tokens, corpos, URLs completas, parâmetros de busca, texto SQL e mensagens de exceção com dados não serão exportados. Isso exigirá configurar e testar a instrumentação automática, pois seus valores padrão podem capturar conteúdo sensível [9]. Os logs locais terão limite de tamanho e rotação, e sua coleta será encerrada junto ao experimento.

Para as medições controladas, os rastros usarão amostragem de 100%, registrada na configuração. A exportação terá fila limitada e falhas não interromperão as consultas; qualquer perda de telemetria será registrada e tornará a coleta incompleta, exigindo repetição da rodada afetada. O encerramento solicitará a exportação pendente antes de recolher os arquivos. OpenTelemetry Collector, Prometheus, Grafana e serviços externos não serão necessários para esse fluxo local [6].

CPU e memória dos contêineres serão coletadas pelo cliente experimental via estatísticas do Docker, a cada segundo; a instrumentação de SQLAlchemy observará o acesso ao banco, sem ser apresentada como coleta de todos os recursos internos do PostgreSQL. As evidências operacionais ficarão separadas da base sintética e de seu hash canônico.

Prometheus e Grafana permanecerão apenas como possibilidades de evolução. A implementação principal, os experimentos e a demonstração serão executados sem esses serviços, usando OpenTelemetry com exportação local e análise dos arquivos. Sua eventual adoção exigirá planejamento próprio, sem ampliar as 56 horas ou alterar os critérios da entrega atual.

### 4.3. Papel da IA

A similaridade de trigramas será uma técnica de recuperação textual; seu uso não representará treinamento de um modelo de aprendizado de máquina. A contribuição para IA será fornecer contratos, população sintética e verdade de referência para que outras PoCs experimentem vinculação de registros, detecção de inconsistências ou avaliação de assistentes.

A discussão avaliará vieses introduzidos pelo gerador e pela frequência de nomes, redução artificial da diversidade, homônimos e correspondências incorretas. Uma pontuação alta não autorizará fusão automática de identidades; o cliente apresentará candidatos e conservará seus identificadores para revisão humana. Dados procedurais não representarão toda a variabilidade do Registro Civil, e métricas obtidas no laboratório não serão generalizadas para produção. Não haverá treinamento, contratação de APIs de modelos ou envio de dados a serviços de IA no recorte mínimo.

## 5. Cronograma de oito semanas

Cada semana terá seis horas de atividades e uma hora de contingência, totalizando 48 horas de execução e oito horas de reserva. A dedicação ficará dentro da faixa de seis a oito horas semanais. A reserva absorverá dificuldades e correções; não financiará funcionalidades adicionais. As semanas serão relativas ao início do trabalho, sem presumir datas oficiais de encerramento da disciplina.

| Semana | Atividades e esforço principal | Dependência | Entrega e critério de conclusão |
|---|---|---|---|
| 1 | Requisitos e recorte (1h); modelo de dados (1,5h); contratos (1,5h); ameaças (1h); critérios de avaliação e versões (1h). **6h + 1h de reserva.** | Catálogo e diretrizes da disciplina. | Especificação mínima, diagrama lógico, rotas e matriz de permissões; cada objetivo associado a uma evidência verificável. |
| 2 | Compose, banco e migrações (2h); gerador e manifesto (2h); comandos de inicialização/carga/reset (2h). **6h + 1h de reserva.** | Modelo e contratos da semana 1. | Base pequena íntegra e ambiente inicializável por um comando; repetir a carga sem duplicação e conferir um reset. |
| 3 | Consultas de atos/eventos e validação (2,5h); autenticação/autorização (2h); testes e exemplos OpenAPI (1,5h). **6h + 1h de reserva.** | Banco e população da semana 2. | Consultas autenticadas e rejeição de credenciais ausentes/inválidas ou papéis indevidos; exemplos somente sintéticos. |
| 4 | Normalização e busca exata (1,5h); trigramas e índices (2h); casos de referência (1,5h); ajuste e congelamento do limiar (1h). **6h + 1h de reserva.** | API e dados coerentes. | Resultados determinísticos e comparação inicial; conjuntos de desenvolvimento e avaliação separados antes da medição final. |
| 5 | Auditoria e permissões correspondentes (2h); limites de consulta (1,5h); duas equipes isoladas (1,5h); testes de abuso e independência (1h). **6h + 1h de reserva.** | Rotas e busca funcionais. | Matriz de acesso exercitada, resposta 429 verificável e reset de A preservando a instância B. |
| 6 | OpenTelemetry, exportação e minimização (2,5h); logs e saúde (0,5h); cliente HTTPX e instruções de integração (1,5h); preparação da carga e coleta de recursos (1,5h). **6h + 1h de reserva.** | Segurança e isolamento da semana 5. | Cliente funcional; métricas e spans exportados localmente, com correlação por trace_id e sem conteúdo sensível. |
| 7 | Contratos, segurança e validação da telemetria (1,5h); qualidade da busca (1h); desempenho e recursos com OpenTelemetry (1,5h); três ciclos de reprodução (1h); correções prioritárias e registro (1h). **6h + 1h de reserva.** | Instrumentação, base maior e cliente. | Evidências preservadas, métricas calculadas e falhas descritas; verificar contagem, correlação e minimização da coleta. |
| 8 | README, arquitetura e limitações (2h); consolidação das evidências (1,5h); roteiro e ensaio (1,5h); revisão final dos artefatos (1h). **6h + 1h de reserva.** | Avaliação da semana 7. | Instalação reproduzida pelas instruções, demonstração ensaiada e distinção explícita entre metas e resultados observados. |

O caminho crítico será contrato → dados → consultas → segurança/isolamento → avaliação. Se a reserva for consumida, serão reduzidos refinamentos de apresentação e integração externa, preservando controles, dados sintéticos, reset e testes de aceitação. Um impedimento persistente será registrado com efeito sobre o cronograma, sem apresentar atividade incompleta como resultado.

OpenTelemetry integrará as atividades obrigatórias das semanas 6 e 7, mantendo o total de 56 horas. O perfil Redis poderá ser experimentado após o limitador da semana 5, somente se houver folga nas atividades principais; caso contrário, permanecerá documentado e desativado. Sua implementação não consumirá a reserva de correções nem será critério de aprovação do núcleo. O estado da opção será informado como planejada, implementada ou avaliada, conforme as evidências existentes.

## 6. Metodologia de avaliação e critérios de aceitação

### 6.1. Contratos, segurança e integração

O inventário OpenAPI será confrontado com uma matriz de testes. Todas as operações publicadas, inclusive saúde, terão caso de sucesso e casos de erro aplicáveis. A cobertura será a proporção de operações com os casos exigidos executados, sem confundi-la com percentual de linhas de código. O critério será 100% das operações cobertas e aprovação de todos os casos obrigatórios.

Serão verificados: token ausente/inválido; token de A recusado por B; papel incompatível; identificador inexistente; filtros/paginação inválidos; tentativas de injeção; excesso de consultas; logs minimizados; auditoria restrita; e resposta 503 sem detalhes internos quando o banco estiver indisponível, seguida de recuperação. Testes do limitador usarão relógio controlado e confirmarão retorno ao atendimento depois da janela. Respostas 429 deliberadamente provocadas serão sucesso desses testes.

Para isolamento, A e B serão inicializadas simultaneamente. Serão registradas contagens, hashes e resposta de uma consulta em B antes e depois do reset de A. O critério será preservação dos dados e do atendimento de B, além da rejeição cruzada de tokens.

O núcleo será testado com Redis ausente. Caso o perfil Redis seja implementado, a mesma matriz verificará o limite de 60 consultas, concorrência na contagem, expiração, isolamento dos contadores, reset e preservação do estado ao reiniciar apenas a API. A falha do Redis deverá produzir 503 nas rotas protegidas e na prontidão, com recuperação após seu retorno. Esses resultados serão identificados como avaliação da opção, sem substituir os testes do modo padrão.

O cliente deverá consumir consulta, busca e eventos pelo contrato publicado. PoCs externas serão contabilizadas à parte, mediante integração executada e documentada. A ausência de outra equipe não bloqueará o cliente; consumidores simulados não contarão como PoCs externas integradas.

### 6.2. Qualidade da busca

As consultas exatas de referência deverão recuperar o conjunto correto de candidatos em 100% dos casos, incluindo homônimos. Esse critério avaliará a igualdade normalizada definida pelo contrato, sem afirmar resolução inequívoca de identidade.

Para pelo menos cem consultas aproximadas reservadas, cada uma terá uma pessoa-alvo conhecida. Recall@5 será a fração de consultas em que esse alvo aparecer entre os cinco primeiros resultados; nesse desenho de um alvo por consulta, equivale à taxa de recuperação do alvo no top 5. A meta experimental será Recall@5 ≥ 0,90. MRR será a média de `1/posição` do alvo nos resultados retornados, atribuindo zero quando ausente, com janela fixa de vinte resultados para todas as consultas.

Serão apresentados valores agregados, tamanho dos grupos e resultados por perturbação. Consultas sem correspondência ficarão fora do denominador dessas métricas; será registrada separadamente a proporção delas que produzir candidatos e a similaridade desses candidatos. A meta será confrontada com os resultados medidos, preservando falhas e exemplos de homônimos. Ajustar o limiar após observar o conjunto reservado exigiria outro conjunto final e seria documentado como nova avaliação.

### 6.3. Desempenho e recursos

O perfil maior conterá dez mil pessoas, com contagens de atos e eventos informadas. Serão registradas CPU, memória disponível, sistema operacional, versões, configuração do banco/API e carga concorrente relevante do host. Índices e base serão preparados antes da coleta.

O cliente HTTPX aplicará cinco requisições por segundo, distribuídas uniformemente por dez credenciais de consulta, resultando em aproximadamente trinta requisições por minuto por credencial. Essa carga ficará abaixo do limite de 60. Haverá trinta segundos de aquecimento e três rodadas de dois minutos, usando a mesma sequência reproduzível, com metade de buscas exatas e metade aproximadas. O cronômetro envolverá a requisição HTTP completa; a taxa efetivamente atingida será registrada se o cliente ou servidor não acompanhar a taxa prevista.

Serão medidos p50 e p95 por tipo de busca, erros inesperados e CPU/memória de API e banco, com amostragem de recursos a cada segundo. As três rodadas serão apresentadas separadamente. Metas iniciais serão p95 ≤ 500 ms para busca exata e ≤ 1 s para aproximada. São metas locais experimentais, não garantias de serviço. Respostas 429 no benchmark indicarão configuração/cadência a revisar e serão reportadas separadamente dos erros 5xx e falhas de transporte; não serão descartadas silenciosamente.

OpenTelemetry permanecerá habilitado no benchmark principal, de forma que seu custo já estará incluído nas metas. O cliente HTTPX será a referência para p50/p95 de ponta a ponta; histogramas e spans explicarão o tempo observado dentro da API e no acesso ao banco. A contagem será conferida pelo incremento dos contadores entre início e fim, sem somar repetidamente exportações cumulativas. Saúde e aquecimento ficarão fora da janela de avaliação. Redis permanecerá desabilitado nessas rodadas; se implementado, sua medição usará rodadas separadas, registrando também seus recursos e mantendo carga e dados equivalentes.

### 6.4. Reprodutibilidade e evidências

Três ciclos completos de carga/reset do mesmo perfil deverão apresentar contagens e hashes canônicos idênticos e integridade aprovada. O tempo de inicialização/reset será registrado separadamente dos downloads, sem meta rígida.

As evidências reunirão manifesto, versões/equipamento, testes, consultas de referência, métricas tabulares, logs minimizados e registro do isolamento. As tabelas distinguirão meta, valor observado, configuração e conclusão. Este planejamento não antecipará valores observados.

Os arquivos locais de métricas e rastros OpenTelemetry integrarão as evidências, junto do intervalo de exportação, amostragem e estado do perfil Redis. Uma sequência controlada de respostas 200, 401, 403 e 429 verificará os contadores; uma consulta válida deverá permitir correlacionar a requisição ao span de banco. Uma entrada sintética com marcadores conhecidos verificará que token, termo pesquisado e texto SQL não aparecem nos arquivos. Falhas e perdas na exportação deverão estar explícitas, sem afetar os hashes dos dados de domínio.

## 7. Riscos e respostas previstas

| Risco | Resposta e impacto esperado |
|---|---|
| Escopo exceder 56 horas | Manter API e PostgreSQL no núcleo, com OpenTelemetry local; Redis dependerá de folga e permanecerá desativado se necessário. |
| APP-05 indisponível ou incompatível | Usar o gerador local; registrar oportunidade futura de adaptação do contrato. |
| Dados sintéticos pouco diversos | Incluir cenários dirigidos, estratificar métricas e explicitar ausência de representatividade produtiva. |
| Similaridade recuperar homônimos incorretos | Exibir candidatos, avaliar por identificador de referência e exigir revisão humana para interpretações. |
| Desempenho variar com o computador | Registrar ambiente e três rodadas; revisar consultas/índices sem ocultar metas não atingidas. |
| Deriva de versões alterar a geração | Fixar versões e comparar manifestos e hashes antes da carga. |
| Reset atingir instância indevida | Selecionar explicitamente o projeto, confirmar alvo e testar A/B antes da demonstração. |
| Tokens ou logs exporem conteúdo | Revisar configuração e testar minimização; substituir credenciais de laboratório caso necessário. |
| Instrumentação exportar dados ou aumentar latência | Permitir somente campos operacionais na exportação, testar com marcadores sintéticos e medir com OpenTelemetry habilitado. |
| Redis opcional indisponível ou estado perdido | Retornar 503 quando o backend selecionado falhar; documentar expiração e reinícios, mantendo o modo padrão independente. |

## 8. Roteiro de demonstração e encerramento

A demonstração planejada terá aproximadamente dez minutos: apresentar problema e arquitetura (1 min); inicializar a instância preparada com um comando e mostrar saúde/documentação (1 min); executar consulta e buscas exata/aproximada (2 min); demonstrar 401, 403, 429 e auditoria minimizada (2 min); executar reset de A e consultar B preservada (2 min); mostrar cliente, manifesto, métricas e um rastro OpenTelemetry correlacionado (2 min). O estado do Redis opcional será informado, sem torná-lo necessário para a demonstração. Imagens previamente obtidas poderão reduzir espera de downloads, condição que será declarada no ensaio.

Antes da entrega da PoC, o checklist exigirá:

- [ ] Ambiente inicializável e instruções verificadas em contexto limpo.
- [ ] Dados exclusivamente sintéticos, manifesto e três reproduções equivalentes.
- [ ] Contratos documentados e operações obrigatórias testadas.
- [ ] Busca avaliada com conjunto reservado e casos negativos separados.
- [ ] Controles de acesso, frequência, auditoria e isolamento demonstrados.
- [ ] Benchmark com equipamento, carga, três rodadas e limitações registrados.
- [ ] OpenTelemetry com métricas e rastros locais, contadores conferidos e ausência de conteúdo sensível verificada.
- [ ] Funcionamento sem Redis demonstrado; se implementado, perfil opcional e testes de falha/isolamento documentados.
- [ ] Cliente demonstrativo funcional e integrações externas contabilizadas corretamente.
- [ ] Documentação final compatível com o que tiver sido efetivamente implementado.

Na entrega documental atual, a validação se limitará à consistência deste plano com o catálogo e com o relatório, compilação LaTeX, confirmação de duas páginas e inspeção visual. Esses controles documentais não substituirão os testes da PoC previstos para as oito semanas.

## 9. Referências de apoio

1. **Catálogo de PoCs da disciplina.** [Arquivo local](propostas_pocs_INE5448.pdf). Diretrizes gerais: páginas numeradas 2–3; REF-08: 14–15; APP-05: 34–36. A paginação do visualizador inclui a folha inicial e poderá diferir da numeração impressa.
2. **FastAPI — Features.** [Documentação oficial](https://fastapi.tiangolo.com/features/). Apoio à escolha de validação e contratos OpenAPI.
3. **PostgreSQL 17 — pg_trgm.** [Documentação oficial](https://www.postgresql.org/docs/17/pgtrgm.html). Similaridade por trigramas e suporte por índices.
4. **Docker Compose — Networking.** [Documentação oficial](https://docs.docker.com/compose/how-tos/networking/). Redes e identificação de projetos Compose.
5. **Faker — Documentation.** [Documentação oficial](https://faker.readthedocs.io/en/master/). Geração procedural, sementes e limites de reprodutibilidade entre versões.
6. **OpenTelemetry Python — Instrumentação e exportadores.** [FastAPI](https://opentelemetry-python-contrib.readthedocs.io/en/latest/instrumentation/fastapi/fastapi.html), [SQLAlchemy](https://opentelemetry-python-contrib.readthedocs.io/en/latest/instrumentation/sqlalchemy/sqlalchemy.html) e [exportação local de métricas e rastros](https://opentelemetry.io/docs/languages/python/exporters/).
7. **Redis — Rate limiter e cliente Python.** [Limitação de consultas](https://redis.io/docs/latest/develop/use-cases/rate-limiter/) e [redis-py](https://redis.io/docs/latest/develop/clients/redis-py/).
8. **Docker Compose — Profiles.** [Documentação oficial](https://docs.docker.com/compose/how-tos/profiles/). Ativação explícita de serviços opcionais.
9. **OpenTelemetry — Handling sensitive data.** [Documentação oficial](https://opentelemetry.io/docs/security/handling-sensitive-data/). Minimização e tratamento de atributos sensíveis antes da exportação.
