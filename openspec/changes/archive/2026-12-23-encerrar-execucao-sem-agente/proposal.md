## Why

Quando a sessão do agente não podia ser criada (container ainda subindo ou fora do ar), a execução
ficava "em andamento" até o portal reiniciar, e o sistema aparecia ocupado.

## What Changes

- O portal espera até 30 segundos pelo agente que ainda está subindo.
- Sem resposta, a execução termina como falha, com um aviso claro no chat.
- Qualquer outro erro do worker também encerra a execução.

## Capabilities

### New Capabilities

### Modified Capabilities

- `agent-harness`: toda execução chega a um estado final.

## Impact

`portal/appaiforge/agent_queue.py`. Sem migração e sem mudança nas imagens dos sistemas.
