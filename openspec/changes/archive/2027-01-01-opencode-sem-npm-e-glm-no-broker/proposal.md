## Why

O teste da 1.22.0 com provedores reais mostrou dois defeitos:

- Na primeira conversa, o OpenCode 1.19.5 instala sozinho um pacote do npm em `~/.config/opencode`. A instalação não
  termina: ocupa um processador inteiro e a memória cresce. Num cluster `kind`, chegou ao limite de 2 GB e o container
  foi derrubado. Acontece nos dois drivers, com ou sem o broker, sempre que o sistema alcança o npm.
- Com o broker ligado, o OpenCode com GLM, o provedor padrão, falha antes de chegar à Z.ai. O portal cadastra o GLM no
  LiteLLM como modelo da OpenAI, e o LiteLLM recusa o parâmetro `thinking`, que o OpenCode envia.

## What Changes

- O supervisor deixa a pasta global de configuração do OpenCode só para leitura antes de subir o agente. O OpenCode pula
  a instalação. O agente continua podendo usar o npm nas apps.
- O portal cadastra o GLM no LiteLLM com o tipo próprio da Z.ai (`zai`), no mesmo endereço de antes.

## Capabilities

### Modified Capabilities

- `agent-runtime`: o agente não instala pacotes por conta própria ao abrir uma conversa.
- `inference-broker`: o GLM funciona pelo broker com os parâmetros que o agente envia.

## Impact

- `base-image/afsupervisor/supervisor.py` e `portal/appaiforge/services/litellm_sync.py`. Sem migração de banco.
- A correção do OpenCode exige a imagem base nova. A do GLM vale na subida do portal, que reenvia o modelo.
