# Proposal

## Why

A change `authenticate-agent-harness-api` fez a API do agente exigir um token de serviço por sistema
e o entregou ao container pela variável de ambiente `AIDB_HARNESS_TOKEN`. O supervisor o retira do
próprio ambiente, mas a variável continua na **configuração do container** (`environment` no Docker,
`env` do Pod no Kubernetes), e todo processo criado por `docker exec` ou pelo exec do Kubernetes a
herda. O portal usa exec para comandos que executam código do workspace (a instalação de
dependências de uma implantação, por exemplo), e esses processos rodam fora do confinamento do
agente. Verificado num container real: `env | grep AIDB_HARNESS_TOKEN` num exec mostra o token. Com
ele, código do workspace cria sessões, envia prompts e responde os pedidos de permissão do agente.

## What Changes

- O container **deixa de receber o token**. Recebe só o **resumo SHA-256** dele, em
  `AIDB_HARNESS_TOKEN_SHA256`. **BREAKING** para o par portal/imagem base: os dois mudam juntos.
- O supervisor e o shim do `claude-code` passam a conferir o token apresentado contra o resumo
  (SHA-256 do que chegou no `Authorization: Bearer`, comparado em tempo constante). Nenhum processo
  do container conhece o token.
- Resumo ausente ou malformado vale como ausência de autenticação: o supervisor não sobe o agente
  e o shim não sobe.
- A variável `AIDB_HARNESS_TOKEN` deixa de existir. Uma imagem nova ignora a variável antiga.
- `docs/seguranca.md` deixa de listar o limite "comandos que o portal executa dentro do container
  herdam o token".

Nada muda na geração e na guarda do token no portal, nem no que o portal envia ao agente.

## Capabilities

### New Capabilities

Nenhuma.

### Modified Capabilities

- `agent-runtime`: o que o container recebe para autenticar a API do agente passa a ser o resumo do
  token, não o token; o supervisor e o agente que confere o próprio token trabalham só com o resumo.

## Impact

- Portal: `portal/appaiforge/harness_auth.py` (`token_digest`, `harness_token_digest`,
  `TOKEN_DIGEST_ENV`) e `portal/appaiforge/provisioning.py` (env entregue ao driver).
- Imagem base: `base-image/afsupervisor/harness_auth.py`, `base-image/afsupervisor/supervisor.py`
  e `base-image/claude-code-shim/shim.py`.
- Drivers Docker e Kubernetes: nenhum código muda; eles repassam a env que o provisionamento monta.
- Sistemas existentes precisam ser reprovisionados com a imagem nova (mesmo passo que
  `authenticate-agent-harness-api` já exige).
- Sem migração de banco.
