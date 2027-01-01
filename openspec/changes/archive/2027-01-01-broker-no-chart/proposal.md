## Why

Com o driver Kubernetes, a chave do provedor de LLM vai no ambiente do container do agente. O broker de inferência evita
isso no Docker, mas o chart não o implanta e fixa a opção como desligada.

## What Changes

- O chart ganha `inferenceBroker.enabled` (desligado por padrão): sobe o broker e, se pedido, o LiteLLM, com os tokens
  gerados e a rede fechada.
- Dá para usar um LiteLLM que já existe, em vez do que o chart sobe.
- Ligar ou desligar o broker recria os Pods dos sistemas com agente.
- O portal passa a insistir em enviar as chaves ao LiteLLM até ele aceitar, também no Docker.
- Dois defeitos antigos, achados no teste de ponta a ponta e corrigidos: o agente chamava sem credencial os provedores
  compatíveis com OpenAI cadastrados pelo admin, e o uso de tokens saía em dobro com o broker ligado.

- Com o broker ligado, sistemas com provedor Anthropic (Claude Code e OpenCode) recebiam 401 ou 404; passam a funcionar.
- **Segurança, também no Docker:** com o próprio token, o agente chegava à API administrativa do LiteLLM por um caminho
  com `..`, e o broker chamava com a chave mestra. Agora só passam as rotas de inferência, de uma lista fechada.
- Remover uma chave, buscar modelos ou editar um provedor passa a valer no LiteLLM sem reiniciar o portal.
- No Docker, ligar ou desligar o broker também recria os containers dos sistemas com agente.

## Capabilities

### Modified Capabilities

- `inference-broker`: implantação pelo chart e sincronização das chaves.
- `llm-provider-catalog`: a configuração do agente diz de qual variável ele lê a credencial.
- `container-driver-kubernetes`: saída dos sistemas para o broker e recriação ao trocar o caminho até o LLM.

## Impact

- Chart, os dois drivers, broker, `services/litellm_sync.py` e docs. Sem migração de banco.
- Com o broker desligado, os objetos do chart não mudam.
