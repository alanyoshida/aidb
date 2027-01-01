## Context

O desenho aprovado está em `docs/superpowers/specs/2026-12-30-credenciais-sob-demanda-design.md`. Aqui ficam só as
decisões desta etapa.

## Goals / Non-Goals

**Goals:** o contrato entre gateway e portal, completo o bastante para as etapas seguintes não mudarem o gateway.

**Non-Goals:** Kubernetes, destinos internos por lista, cofres externos e LiteLLM.

## Decisions

**D1. A chave do sistema nunca trafega.** O desenho previa um token enviado ao portal. O gateway divide a rede com o
container da app, e o caminho até o portal é HTTP. Com um token no cabeçalho, quem lesse esse tráfego teria o token e
a credencial. Em vez disso, pedido e resposta são selados com Fernet, usando uma chave derivada da chave mestra, do
sistema e de uma versão. Fernet já é a cifra do projeto, e a biblioteca está na imagem base. Alternativa: TLS entre
sidecar e portal, que exigiria distribuir certificados. Cada mensagem leva a operação e a direção (`op` no pedido,
`reply` na resposta), para um pedido interceptado não ser devolvido ao gateway como resposta.

**D2. A chave muda a cada criação do gateway.** A versão em `systems` sobe quando o sidecar é criado, e a chave do
anterior deixa de valer.

**D3. Impressão digital da chave no rótulo do container.** `v1-<16 hex>` do SHA-256 da chave. A reconciliação compara
com a esperada: rótulo ausente é o modelo antigo, e rótulo diferente é chave trocada. Os dois casos recriam só o
sidecar.

**D4. Conferência de no máximo 5 segundos, só com uso.** Sem chamadas, o gateway não consulta o portal.

**D5. A credencial só é usada com a configuração que a cita.** A resposta traz a revisão. Se ela não for a da rota,
o gateway relê a configuração. Sem isso, um alias reaproveitado para outro segredo mandaria a chave nova ao destino
antigo.

**D6. Recusa do portal não é queda.** Pedido recusado (401) bloqueia na hora; a tolerância de 15 minutos vale só para
portal inalcançável ou com erro 5xx.

**D7. Chamadas em andamento terminam.** Antes, revogar cortava respostas em fluxo, porque o sidecar era recriado.
Agora a revogação vale para as próximas chamadas. A exceção é ficar sem nenhuma API ativa: o
gateway deixa de ser necessário, é removido, e as chamadas em andamento caem.

**D8. O gateway acompanha a imagem do portal.** O portal e o gateway falam um formato próprio, então a troca da
imagem base configurada também torna o gateway não vigente. A imagem é obtida antes de invalidar a chave: sem ela, o
gateway em execução continua. A exceção é o do modelo antigo, que não consulta o portal: quando alguém pede uma
mudança (revogar, por exemplo), ele é removido antes de a imagem ser procurada, para as chamadas pararem na hora.

## Risks / Trade-offs

- O portal entra no caminho das chamadas → tolerância de 15 minutos e consulta com limite de 3 segundos.
- Relógios fora de sincronia recusariam pedidos → tolerância de 60 segundos.
- Quem capturar um pedido de registro pode repeti-lo por 60 segundos e duplicar linhas da auditoria. Não expõe
  credencial nem apaga registro; aceito, para o portal não ter de guardar os pedidos recentes.

## Migration Plan

Atualizar portal e imagem base juntos. A migração só acrescenta uma coluna. Voltar à versão anterior: a reconciliação
antiga não reconhece o sidecar novo, então é preciso remover os containers `*-apigw`, que ela recria.
