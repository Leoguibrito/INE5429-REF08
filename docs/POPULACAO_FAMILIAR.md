# População familiar de três gerações

`familiar-v2` é o padrão **somente das novas instâncias**. O gerador é procedural e estatístico, com Faker `pt_BR` para prenomes e sobrenomes de origem; não usa modelo de IA. `legado-v1` mantém o gerador original, inclusive normalização, nomes, contagens, hashes e manifesto. Os executores das entregas históricas selecionam explicitamente esse perfil.

## Modelo e preparação

A migração aditiva `0003_family` acrescenta `pessoas.nome_nascimento`, o tipo de ato `uniao_estavel` e a tabela `filiacoes`. Ela preenche o nome de nascimento dos registros existentes com o nome anterior, sem apagar pessoas ou atos. O campo permanece anulável para cargas legadas; a resposta familiar usa o nome atual nesse caso. A migração recusa downgrade com filiações ou uniões estáveis presentes.

Cada filiação contém `filho_id`, `responsavel_id`, natureza (`biologica` ou `adotiva`), papel, `data_inicio` e `ato_id` do nascimento. Chaves estrangeiras, papéis únicos por filho/natureza e restrições de natureza/papel limitam cada criança a dois genitores e dois adotantes distintos. A validação da carga também verifica cronologia, ausência de ciclos, parentesco conhecido nas uniões e profundidade máxima de dois níveis de ascendência. Não há operações públicas de escrita.

O gerador cria primeiro os fundadores, depois filhos e netos. Cada vida é sorteada uma vez: uma morte precoce permanece na população e pode impedir reprodução. A geração busca proporções 40/35/25%; registra as proporções efetivas e pode preencher vagas com pessoas sem ascendência conhecida. Os fundadores são deliberadamente antigos para permitir três gerações até a referência; isso produz seleção e não corresponde à pirâmide etária brasileira.

Os filhos herdam o último sobrenome de cada genitor, sem repetir sobrenomes iguais. A adoção preserva `nome_nascimento` e atribui sobrenomes dos adotantes ao nome atual. A busca mantém o **nome atual** como padrão e agora admite `campo_nome=nascimento|todos`, informando qual nome correspondeu e preservando o identificador. Consulte [Extensões da busca](EXTENSOES_BUSCA.md). A adoção é um evento `adocao_registrada` associado ao ato de nascimento e aos vínculos adotivos. Não são modelados todos os efeitos jurídicos de filiação, dissolução de uniões ou mudança de sobrenome pelo casamento.

## Políticas configuráveis

São limites do cenário sintético; não são estimativas demográficas nem recomendações médicas ou jurídicas.

| Regra | Campo JSON | Padrão |
|---|---|---|
| Idade na união | `union_min_age`, `union_max_age` | 18–75 anos completos |
| Diferença entre parceiros | `max_partner_gap` | 15 × 365,2425 dias |
| Genitora ao nascimento | `mother_min_age`, `mother_max_age` | 18–45 anos completos |
| Outro genitor ao nascimento | `father_min_age`, `father_max_age` | 18–65 anos completos |
| Intervalo entre irmãos | `sibling_spacing_days` | Pelo menos 300 dias; sem gêmeos |
| Filhos por núcleo | `children_weights` | 1/2/3 filhos com pesos 0,30/0,50/0,20 |
| Tipo de união | `marriage_fraction` | Probabilidade 0,70 de casamento; restante união estável |
| Adoção | `adoption_fraction` | Meta de 0,05 dos menores elegíveis da terceira geração, arredondada para cima |
| Janela da adoção | `adoption_min_days`, `adoption_max_age` | Desde 30 dias; antes do aniversário de 18 anos |
| Idade dos adotantes | `adopter_min_age`, `adopter_child_gap` | Adultos ≥18 anos e diferença ≥18 anos ao nascimento |
| Metas geracionais | `generation_targets` | `[0.40, 0.35, 0.25]` |

Os pares são formados dentro da mesma geração, com uma união por pessoa neste recorte; a reprodução ocorre após a união. Participantes precisam estar vivos nas datas dos vínculos. As restrições reprodutivas não são aplicadas aos adotantes. Uma morte neonatal pode ocorrer no próprio dia do nascimento. Datas são dias civis; vínculos de união/adoção no dia do óbito são recusados de forma conservadora.

O pareamento é limitado aos candidatos disponíveis, sem laços de rejeição ilimitados. Configurações incapazes de produzir três gerações, adoção e ambos os tipos de união nos perfis de mil/dez mil pessoas falham com `ValueError`. As APIs/CLIs operacionais minimizam mensagens internas; a configuração registrada e os testes permitem diagnosticar a regra incompatível. Pesos são probabilidades de sorteio: as proporções finais podem diferir por tamanho, truncamento de metas e sobrevivência.

## Mortalidade offline

Fonte: [IBGE, Tábua Completa de Mortalidade 2024, ambos os sexos](https://ftp.ibge.gov.br/Tabuas_Completas_de_Mortalidade/Tabuas_Completas_de_Mortalidade_2024/xlsx/ambos_os_sexos.xlsx). A planilha original e sua representação normalizada estão em `dados/demografia/`. A representação contém URL, ano, unidades, idades, `qx`, `lx`, esperança residual e descrição da cauda.

- SHA-256 original: `46271f7a0b3529a817cd912e4a2f86e9e6acca89b18746c9049fa9da1244dd36`.
- SHA-256 normalizado: `70fa3a82b335c193d39adf9d0c8547c071fb2cc0a2e4e9aa6117d74d316f79c5`.
- De 0 a 89 anos, `qx/1000` é a probabilidade anual condicional de morte. O sorteador usa a distribuição acumulada e distribui o instante uniformemente dentro do intervalo anual.
- No intervalo aberto 90+, a probabilidade tabulada encerra a vida **nesse intervalo**, não exatamente aos 90 anos. A cauda é exponencial com média residual de **5,0537856 anos**, indicada pela tábua.
- A esperança de vida ao nascer da fonte é **76,6078837 anos**. Somente óbitos até a referência são registrados; a população restante está censurada à direita.

Aplicar a mesma tábua de período a todas as gerações ignora mudanças históricas. A interpolação uniforme dentro do ano e a cauda exponencial também são hipóteses. A avaliação do sorteador usa cem mil vidas **sem restrições familiares** e compara sobrevivência até 90 anos e média de vida. Não compara a média dos óbitos observados na população censurada com a esperança ao nascer.

## Comandos e configuração por instância

Na raiz do projeto, após instalar `requirements.lock` na `.venv` e executar a preparação do PostgreSQL local:

```bash
# Nova instância familiar; limiar explícito da demonstração consolidada:
make local-up PYTHON=.venv/bin/python INSTANCIA=minhafamilia PORTA=8031 LIMIAR=0.55
# Perfil grande; nome diferente para preservar o primeiro:
make local-up PYTHON=.venv/bin/python INSTANCIA=minhaavaliacao PORTA=8033 TAMANHO=10000 LIMIAR=0.55
# Nova instância histórica:
make local-up PYTHON=.venv/bin/python INSTANCIA=meulegado PORTA=8032 PERFIL=legado-v1
# Geração offline com manifesto ao lado do JSON:
make data PYTHON=.venv/bin/python PERFIL=familiar-v2 TAMANHO=1000
# Regras alternativas em JSON, em uma nova instância:
make local-up PYTHON=.venv/bin/python INSTANCIA=alternativa PORTA=8041 REGRAS=runtime/regras.json
```

`population.json` registra perfil, tamanho, semente, referência e todas as regras efetivas; `manifest.json` acrescenta contagens, estatísticas, versões e hashes do domínio/fontes. Na primeira reutilização, manifestos anteriores sem `profile` são reconhecidos como `legado-v1`. Omitir parâmetros mantém o registro. Solicitar dados divergentes é recusado antes de recarregar. A carga idêntica é idempotente.

```bash
# Reset explicitamente confirmado, exclusivo desta instância:
make local-reset PYTHON=.venv/bin/python INSTANCIA=minhafamilia PORTA=8031 \
  CONFIRMAR=minhafamilia PERFIL=familiar-v2 LIMIAR=0.55
# Docker: duas equipes/portas diferentes, volumes e redes separados:
MINICIC_THRESHOLD=0.55 make up PYTHON=.venv/bin/python EQUIPE=minhafamiliadocker PORTA=8034
make up PYTHON=.venv/bin/python EQUIPE=meulegadodocker PORTA=8035 PERFIL=legado-v1
MINICIC_THRESHOLD=0.55 make reset PYTHON=.venv/bin/python EQUIPE=minhafamiliadocker CONFIRMAR=minhafamiliadocker
make down PYTHON=.venv/bin/python EQUIPE=minhafamiliadocker
```

O reset exporta auditoria/telemetria e interrompe somente a API confirmada. A exclusão e a recarga do domínio ocorrem na mesma transação; população inválida provoca rollback. A API é reiniciada mesmo se a operação falhar. Credenciais e outra instância permanecem preservadas. No Compose, os arquivos demográficos fazem parte da imagem, e o estado é exportado do volume operacional para `runtime/<equipe>/`. Nunca execute instância nativa e Compose com o mesmo nome ou porta.

## Interface e demonstrações

`GET /api/v1/pessoas/{pessoa_id}/familia` requer papel `consulta`, com auditoria antes da liberação e limitador compartilhado de 60 requisições/60 s. `auditoria` continua sem acesso ao domínio. A resposta contém a pessoa consultada, ancestrais distintos e vínculos tipados/datas, até os avós; no máximo 21 pessoas. Não inclui descendentes. Pessoas sem ascendência conhecida retornam somente seu próprio nó. Erros 401/403/404/429/503 são minimizados; falha da auditoria não libera dados.

Exemplo verificável no perfil familiar de mil pessoas, semente 42:

- **Ramo biológico de três gerações:** Gabriela Silva (`SYN-PESSOA-000101`, 1946) e Henrique Teixeira (`…000018`, 1936) → Emilly Silva Teixeira (`…000548`, 1972) → Cecília Teixeira Fogaça (`…000774`, 2012). O outro genitor é Gael Henrique Carvalho Fogaça (`…000725`).
- **Adoção em 02/12/2015:** a mesma pessoa `SYN-PESSOA-000774` passa a se chamar **Cecília Araújo Ribeiro**. O nome de nascimento permanece **Cecília Teixeira Fogaça**. Adotantes: Maria Liz Pacheco Araújo (`…000466`) e Rodrigo Conceição Ribeiro (`…000727`). A resposta completa contém 13 pessoas e 12 vínculos, incluindo ascendência dos responsáveis biológicos e adotivos.

Para consultar sem imprimir tokens no terminal, com a instância desse perfil executando:

```bash
.venv/bin/python - <<'PY'
import json
from pathlib import Path
import httpx
credenciais=json.loads(Path('.secrets/minhafamilia/credentials.json').read_text())
resposta=httpx.get('http://127.0.0.1:8031/api/v1/pessoas/SYN-PESSOA-000774/familia',
    headers={'Authorization': 'Bearer '+credenciais['consulta']},trust_env=False)
resposta.raise_for_status()
print(json.dumps(resposta.json(),ensure_ascii=False,indent=2))
PY
```

## Avaliação e limites

Coleção definitiva: `evidencias/familiar-v2/20261117T145853231740Z/`. O protocolo cria diretórios únicos, recusa sobrescrita e verifica código/entradas ao prosseguir por etapas. Execuções incompletas permanecem marcadas; não compõem a aceitação.

```bash
make family PYTHON=.venv/bin/python
# Use o caminho da coleção exibido pelo comando anterior:
MINICIC_THRESHOLD=0.55 make family-docker PYTHON=.venv/bin/python RUN_ARGS="--run evidencias/familiar-v2/<id>"
.venv/bin/python scripts/family_evaluation.py --stage final --run evidencias/familiar-v2/<id>
```

O protocolo usa somente `familia-a/b/eval` (portas 8031–8033) e `familia-docker/familia-docker-legado` (8034–8035). Cria bancos `_test` dedicados e usa confirmação explícita nos três resets. A revogação real de INSERT na auditoria é restaurada em `finally`; a parada real do PostgreSQL Docker também possui reinício obrigatório. Os serviços dessas novas instâncias permanecem disponíveis para demonstração e podem ser encerrados pelos comandos `local-down`/`down`. Não afeta instâncias anteriores.

Os critérios incluem três gerações equivalentes em ambos os tamanhos/perfis, migração legada sem mudança do hash, filiações, nomes, cronologia, fronteiras etárias, óbito neonatal, carga idempotente, rollback e contratos de segurança da genealogia. A avaliação de busca usa dez mil pessoas, cem positivos (vinte em cada um de cinco estratos), vinte negativos separados e limiar **0,55 congelado**, sem ajuste pelos resultados. A seleção de alvos usa semente **405** e evita os IDs de desenvolvimento/reserva da Parcial 3. A identidade dos alvos é sempre o identificador sintético.

Acentos/espaços são casos resolvidos pela normalização. Trigramas recuperam candidatos, não identificam pessoas. Homônimos e nomes herdados podem empatar mesmo com score 1,0; a ordem por ID não é prova de identidade. A amostra é pequena, artificial e específica. Uma nova distribuição de nomes e outro conjunto de consultas impedem atribuir diferenças em relação ao legado a melhoria do algoritmo. Na coleta de 17/11/2026, o desempenho da nova população ainda não havia sido medido. O benchmark familiar foi acrescentado no protocolo posterior, descrito em [Extensões da busca](EXTENSOES_BUSCA.md); os números antigos permanecem históricos.

### Resultados efetivamente medidos

| Medida | Resultado |
|---|---|
| Suíte, ambos os perfis / PostgreSQL 17 | 174 aprovados; zero falhas, erros ou omitidos |
| Recall@5 / MRR@20, 100 positivos | 1,000 / 0,990 |
| Cada um dos cinco estratos | 20/20 alvos no top-5 |
| Busca exata | 100/100 conjuntos de candidatos corretos |
| Negativas | 0/20 consultas com candidatos |
| Mortalidade: desvio máximo de sobrevivência | 0,00191845 (meta ≤0,01) |
| Mortalidade: diferença da média de vida | 0,095704 ano (meta ≤0,5) |
| Reset nativo | Três ciclos com hash e contagens iguais; B atendeu 200 e preservou credenciais |
| Docker | Dois perfis, carga idempotente, reset válido/inválido e recuperação real do banco |

Mil pessoas: 1.727 atos (1.000 nascimentos, 275 casamentos, 88 uniões estáveis, 364 óbitos), 1.206 filiações, 3.290 participações e 1.730 eventos. Dez mil: 17.191 atos (10.000 nascimentos, 2.541 casamentos, 1.089 uniões estáveis, 3.561 óbitos), 12.050 filiações, 32.821 participações e 17.216 eventos. Adoções: 3/25, respectivamente. As proporções biológicas realizadas foram 40/35/25% em ambos os tamanhos.

Os 94/100 e seis alvos fora do top-5 da Parcial 4 são resultados **históricos do legado**; os seis também ficaram ausentes do top-20 observado. O resultado novo não elimina essa evidência nem demonstra correção do algoritmo. As primeiras coleções desta implementação registram tentativas incompletas de testes/executor e não são a aceitação definitiva. Fontes de cada resultado e falas da apresentação estão em `Apresentacao/roteiro-ref08-workshop.md`.

As vinte negativas são marcadores artificiais distantes de nomes, não uma amostra de homônimos ou de consultas reais sem alvo. O resultado 0/20 não estima falsos positivos em identificação civil. Dois alvos positivos ficaram em segundo lugar, explicando MRR@20=0,990 mesmo com Recall@5=1,000.
