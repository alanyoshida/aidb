## Why

O confinamento de rede por porta usa o Landlock, que só confere conexões TCP. O kernel trata MPTCP
e SCTP como protocolos à parte: um processo confinado que abra o socket com um deles não passa pela
regra de portas.

## What Changes

- O filtro de syscalls do agente passa a negar socket IP de fluxo com protocolo diferente de TCP.
- A app gerada, no modo `sandboxed`, recebe a mesma negação junto da regra que nega as portas da
  API do agente.

## Capabilities

### New Capabilities

### Modified Capabilities

- `agent-sandbox`: a regra de portas vale também para quem tenta outro protocolo de fluxo.

## Impact

`base-image/afsupervisor/sandbox.py`. Sistemas existentes recebem a proteção ao serem recriados com
a imagem nova. Quem tenta MPTCP por padrão volta ao TCP comum.
