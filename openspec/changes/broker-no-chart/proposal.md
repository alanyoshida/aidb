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

## Capabilities

### Modified Capabilities

- `inference-broker`: implantação pelo chart e sincronização das chaves.
- `container-driver-kubernetes`: saída dos sistemas para o broker e recriação ao trocar o caminho até o LLM.

## Impact

- Chart, driver Kubernetes, `services/litellm_sync.py` e docs. Sem migração de banco.
- Com o broker desligado, os objetos do chart não mudam.
