# Executar o Mini-CIC com Docker

O Docker Desktop respondeu ao daemon fora do sandbox do agente. Em 17/11/2026 foram validados a inicialização com Compose, quatorze casos HTTP, a repetição da carga sem duplicação e a recuperação após parada real do PostgreSQL. A API permaneceu com UID 1000, e a porta ficou restrita ao loopback.

## Execução usual

Na raiz do projeto, com Docker Desktop aberto e a `.venv` já preparada:

```bash
docker version
docker compose version
MINICIC_THRESHOLD=0.55 make up EQUIPE=workshopdocker PORTA=8021 PYTHON=.venv/bin/python
.venv/bin/python scripts/demo.py \
  --base-url http://127.0.0.1:8021 \
  --credentials .secrets/workshopdocker/credentials.json \
  --output runtime/workshopdocker/demo.json
make down EQUIPE=workshopdocker PORTA=8021 PYTHON=.venv/bin/python
```

O endereço da documentação da API é `http://127.0.0.1:8021/docs`. As credenciais ficam na pasta local `.secrets/workshopdocker/`; não as copie para o Git ou slides. O comando de subida recria apenas a API da equipe escolhida, atualizando imagem e autenticação. Equipes diferentes possuem volumes e redes próprios. Não reutilize uma porta ocupada.

O limiar é definido explicitamente no comando de subida. Sem a variável, o padrão de desenvolvimento continua sendo 0,30. O perfil da demonstração usa 0,55.

## Erro do gerenciador de credenciais

Na execução do agente, o download das imagens públicas encontrou `gpg: decryption failed: No secret key`. Para validar sem alterar o login e os arquivos pessoais do Docker, foi usado um diretório temporário com autenticação vazia. Se esse erro também ocorrer no seu terminal, execute em um shell separado:

```bash
export DOCKER_HOST=unix:///home/leoguibrito/.docker/desktop/docker.sock
export DOCKER_CONFIG="$(mktemp -d /tmp/minicic-docker-public.XXXXXX)"
printf '%s\n' '{"auths":{},"cliPluginsExtraDirs":["/usr/lib/docker/cli-plugins"]}' > "$DOCKER_CONFIG/config.json"
MINICIC_THRESHOLD=0.55 make up EQUIPE=workshopdocker PORTA=8021 PYTHON=.venv/bin/python
```

O socket e o diretório de plugins acima correspondem ao Docker Desktop deste computador Linux. O diretório temporário atende somente ao acesso anônimo a imagens públicas. Ele não corrige nem substitui as credenciais de registries privados. Use esse mesmo shell para `make down` e depois feche-o para descartar as variáveis. Não foi necessário executar `docker logout`, apagar credenciais ou mudar permissões do socket.

## Ajuste de volumes no Docker Desktop

O compartilhamento de pastas do Docker Desktop produziu `PermissionError` ao escrever `/runtime/manifest.json` com o UID não root da API. O Compose agora usa volumes nomeados distintos para autenticação, estado operacional e banco. Um processo temporário prepara as permissões e recebe somente os hashes de autenticação pela entrada padrão. A API continua com autenticação montada somente para leitura e usuário não root. Não há necessidade de `chmod 777`.

`make up` exporta os arquivos operacionais iniciais para `runtime/<equipe>/`. `make down` exporta o estado atual e remove os contêineres e a rede dessa equipe, preservando os volumes. Se a exportação falhar, o encerramento ainda será tentado. Não use `docker compose down -v` para uma instância cujos dados deseja preservar.

## Alcance da validação

Evidências: `evidencias/docker-workshop/20261117T141013Z/`.

- Perfil de mil pessoas, 1.200 atos e 1.200 eventos, PostgreSQL 17.11, limiar 0,55.
- Quatorze casos do cliente HTTPX com os códigos esperados, incluindo busca, auditoria e recusas.
- Banco parado: processo ativo em 200, prontidão e consulta autenticada em 503.
- Banco reiniciado: atendimento recuperado com o mesmo PID da API.
- Repetição da carga com `loaded: false` e contagens preservadas.
- API com UID 1000 e exposição somente em `127.0.0.1:8021`.
- Contêineres da validação encerrados ao final. Arquivos e volumes preservados.

As métricas de busca e desempenho apresentadas nos slides são da execução Linux nativa da Parcial 4, de 6/11/2026. Não representam um novo benchmark Docker. A correção também passou pelos 54 testes unitários existentes; a chamada unitária não executou os 56 testes marcados como integração.
