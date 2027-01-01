## Context

Etapa 2 do desenho aprovado em `docs/superpowers/specs/2026-12-30-credenciais-sob-demanda-design.md`. A etapa 1 entregou
o contrato entre gateway e portal, que não muda de driver. Aqui ficam só as decisões desta etapa.

## Goals / Non-Goals

**Goals:** o mesmo gateway no Kubernetes; destinos internos declarados por quem instala.

**Non-Goals:** cofres externos e LiteLLM como origem (etapas 3 e 4); mudar o proxy de saída; `internalOrigins`.

## Decisions

**D1. O gateway é um container do Pod, só com API ativa.** Divide a rede com a app e escuta em loopback, como no Docker.
O spec de um Pod é imutável: ligar ou desligar uma API já passa por `provision`, porque muda o ambiente da app.

**D2. A chave gira a cada criação do Pod** e vai no Secret do sistema, só para o container do gateway. A impressão
digital da chave e o resumo da configuração ficam em anotações do Pod.

**D3. O que conta como divergência.** Com API ativa: gateway ausente, chave não aceita ou configuração diferente. A
imagem já é conferida para todos os containers. Gateway **sobrando**, sem API ativa, não conta: recriar o Pod reiniciaria o
agente para tirar um container que já recusa tudo. Ele sai na próxima recriação.

**D4. `refresh_api_gateway` não recria o Pod.** Reaplica a política de rede, porque a porta do destino pode ter mudado. O
resto o gateway busca sozinho. Se faltar o gateway, a reconciliação resolve.

**D5. Destino interno é uma lista de quem instala.** `APPAIFORGE_API_GATEWAY_INTERNAL_DESTINATIONS` (JSON), no chart
`apiGateway.internalDestinations`. Casa por esquema, host e porta exatos. Uma lista inválida impede o portal de subir:
ignorá-la em silêncio deixaria uma API fora do ar sem explicação. Alternativa: marcar na tela, descartada, porque um
admin da tela abriria a rede interna às apps.

**D6. O portal marca a rota como interna, e o gateway obedece.** A marca vai na configuração selada e é calculada a cada
consulta. Tirar da lista um destino em `http` ou em rede privada e reiniciar o portal o bloqueia em até 5 segundos depois
da volta. Um `https` público, ou privado com a opção global ligada, volta a ser um destino comum e segue atendido: para
cortá-lo, desative a API. Uma rota recusada não derruba as outras: só o alias dela responde erro.

**D7. Metadados de nuvem e loopback são recusados sempre**, pelo IP resolvido. `169.254.0.0/16` e `fe80::/10` já eram;
entram `fd00:ec2::254` e `100.100.100.200`, que estão em faixas privadas comuns.

**D8. A política de rede do destino interno é uma regra própria.** Libera só os Pods (namespace e rótulos) ou faixas
declarados, sem entrar na regra geral de saída. A política vê a porta do Pod, não a do Service: `podPort` a informa quando
são diferentes. Sem rótulos nem faixas declarados, o destino cai na regra geral, também pela `podPort`, e `egressExceptCidrs` ainda vale.

## Risks / Trade-offs

- A política vale para o Pod inteiro: a app alcança o destino direto, sem a credencial. Limite já documentado.
- Em `http`, a credencial atravessa a rede do cluster em claro. É escolha de quem instala, e fica documentada.
- Ligar uma API reinicia o agente do sistema, como no Docker.

## Migration Plan

Nenhuma ação. Nenhum sistema no Kubernetes tem API ativa hoje. Para voltar à versão anterior, desligue antes as APIs
externas: o portal antigo não conhece o container e recria o Pod sem ele só na próxima divergência.
