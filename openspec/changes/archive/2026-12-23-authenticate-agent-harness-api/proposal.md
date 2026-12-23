# Proposal

## Why

A API HTTP do agente de cada sistema (o `opencode serve` e o shim do perfil `claude-code`) não
exige credencial nenhuma e escuta em todas as interfaces do container. Quem alcança a porta cria
sessões, envia prompts, lê o fluxo de eventos das conversas e, o mais grave, **responde os pedidos
de permissão do próprio agente**, contornando a aprovação que deveria passar pelo portal. Alcançam a
porta: qualquer outro workload da rede interna (rede Docker ou cluster) e a app gerada do próprio
sistema, por `127.0.0.1`, já que ela roda no mesmo namespace de rede do agente.

## What Changes

- O portal gera um **token de serviço por sistema**, guarda-o cifrado e o envia em toda chamada à
  API do agente (`Authorization: Bearer`).
- O container recebe o token por variável de ambiente; o supervisor (PID 1) o retira do ambiente
  antes de criar qualquer filho e se torna não inspecionável por `/proc`, de modo que nem a app
  gerada nem o agente herdam ou leem o token.
- Perfil `opencode`: o supervisor passa a servir, na porta do harness, um **proxy autenticador**
  próprio (comparação em tempo constante). O `opencode serve` deixa de escutar em `0.0.0.0` e passa
  a escutar só em loopback, numa porta interna, protegido pela autenticação nativa dele com uma
  senha gerada a cada boot, que só o supervisor conhece além do próprio agente.
- Perfil `claude-code`: o shim exige o token em toda rota, com comparação em tempo constante, não
  repassa o token à CLI e se torna não inspecionável por `/proc`.
- Chamada sem token ou com token errado recebe **401**. Sem token no ambiente, o supervisor **não
  sobe o agente** (falha explícita), em vez de subir uma API aberta.
- No modo `sandboxed`, a app gerada passa a subir com uma regra de rede que nega conexão TCP às
  portas do harness, fechando o caminho por `127.0.0.1`.
- Driver Kubernetes: o `Service` de um sistema só implantação deixa de publicar a porta do harness
  (não há agente atrás dela). Para sistemas com agente a porta continua no `Service`, porque é por
  ela que o portal alcança o agente.
- Fora de escopo: NetworkPolicy por sistema (change própria) e autenticação dos listeners do proxy
  de banco e do MCP.

## Capabilities

### New Capabilities

(nenhuma)

### Modified Capabilities

- `agent-harness`: a API do agente passa a exigir o token de serviço do sistema em toda chamada.
- `agent-runtime`: o perfil declara como o agente é autenticado; o supervisor guarda o token, serve
  o proxy autenticador e não sobe o agente sem token.
- `agent-sandbox`: no modo `sandboxed`, a app gerada não alcança as portas do harness.
- `container-driver-kubernetes`: a porta do harness só é publicada no `Service` de sistemas com
  agente.

## Impact

- Portal: `harness_auth.py` (novo), `harness/opencode.py`, `harness/claude_code.py`,
  `agent_queue.py`, `agent_profiles.py`, `provisioning.py`, `models.py`, uma migração (coluna
  `systems.harness_token_encrypted`), `drivers/kubernetes_driver.py`.
- Imagem base: `afsupervisor/harness_auth.py` (novo), `afsupervisor/supervisor.py`,
  `afsupervisor/sandbox.py`, `claude-code-shim/shim.py`.
- Implantação: sistemas existentes só ficam protegidos depois de reprovisionados com a imagem nova
  (o portal já envia o token a containers antigos, que o ignoram). No driver Kubernetes a
  reconciliação recria os Pods quando a imagem muda; no driver Docker o reprovisionamento é manual.
- Documentação: `docs/seguranca.md`.
