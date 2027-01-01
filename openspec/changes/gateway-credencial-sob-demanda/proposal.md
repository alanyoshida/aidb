## Why

O gateway de saída recebe a chave pronta numa variável de ambiente, e trocar qualquer coisa recria o sidecar.
Isso impede o gateway no Kubernetes, onde recriaria o Pod, e não serve para tokens temporários. Esta change é a
etapa 1 de `docs/superpowers/specs/2026-12-30-credenciais-sob-demanda-design.md`, só no driver Docker.

## What Changes

- O gateway pede ao portal a configuração e a credencial, e guarda as duas só na memória.
- Revogar, trocar a chave, mudar o limite ou desligar a internet vale em até 5 segundos, sem recriar o sidecar.
- Cada gateway tem uma chave própria do sistema, que nunca trafega: com ela assina os pedidos e abre as respostas.
- Com o portal fora do ar, o gateway segue por até 15 minutos com o que tem.
- Excluir um segredo deixa de recriar o sistema.
- Sidecars do modelo antigo são trocados na primeira reconciliação ou na primeira mudança que os afete.
- `APPAIFORGE_API_GATEWAY_SERVICE_TOKEN` deixa de ser obrigatório.

## Capabilities

### Modified Capabilities

- `external-api-gateway`: credencial sob demanda, identidade por sistema, tolerância a portal fora do ar.
- `external-secret-access`: revogação e limite em até 5 segundos.
- `external-secrets`: troca e exclusão em até 5 segundos, sem recriar o sistema.
- `portal-installation`: o token global do gateway deixa de ser obrigatório no compose de produção.

## Impact

- `base-image/apigateway/`, `portal/appaiforge/` (rotas internas, driver Docker, chaves derivadas), compose e docs.
- Uma migração Alembic, com uma coluna em `systems`.
- A imagem base e o portal precisam ser da mesma versão, como já é a regra.
