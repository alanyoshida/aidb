## Context

O broker e o LiteLLM já existem e rodam no compose (ADR 0020). Falta o chart subi-los e o driver levar os sistemas até
eles.

## Decisions

**D1. O broker usa a imagem do portal**, como no compose, em um Deployment próprio, sem ServiceAccount, sem root e com a
raiz só leitura. Uma réplica: o cancelamento de uma execução vale na memória de quem a atende.

**D2. O LiteLLM é do chart ou de fora.** O do chart fica preso ao mesmo digest do compose. Ele tem usuário e banco
próprios no Postgres do portal, criados por um initContainer: não lê o banco do portal, onde estão as credenciais
cifradas. Com `litellm.create=false`, `litellm.baseUrl` aponta para um existente.

**D3. Tokens gerados, como os outros do chart.** São três chaves novas no Secret, só com o broker ligado. Com
`existingSecret`, quem instala as inclui.

**D4. Rede por Pod, não por porta.** Cada sistema com agente ganha uma regra de saída só para os Pods do broker. Ela vale
mesmo com as faixas do cluster negadas em `egressExceptCidrs`, e a porta do broker não abre para outros destinos. O
broker só aceita os sistemas e o portal; o LiteLLM, só o portal e o broker.

**D5. O caminho até o LLM fica numa anotação do Pod**, e a reconciliação recria o Pod quando ela difere. A credencial e o
endereço vão no ambiente do agente, que só muda assim. Sem isso, um sistema existente seguiria com a chave real.

**D6. O envio das chaves insiste.** No cluster, portal e LiteLLM sobem juntos, e o LiteLLM leva mais tempo. Uma tentativa
só deixaria o catálogo vazio até o próximo reinício do portal. Uma recusa (4xx) não se repete e vai para o log, sem o
corpo da resposta, que pode trazer a chave.

O envio compara o que o LiteLLM tem com o que deveria ter, por uma impressão digital em cada modelo. Assim só troca o
que mudou, apaga o que sobrou (chave removida com o LiteLLM fora do ar) e roda sempre em segundo plano. Um LiteLLM serve
a um portal só: o envio apaga os modelos `aidb:` que o portal não conhece.

**D7. Portal de produção não tem broker.** Ele só roda sistemas sem agente; o chart recusa a combinação.

**D8. Lista fechada de rotas no broker.** O broker chama o LiteLLM com a chave mestra, que também abre a API
administrativa. Uma chave virtual só de inferência seria outra camada, mas exigiria criá-la e renová-la; a lista fechada
basta para o agente não sair das rotas de inferência.

## Risks / Trade-offs

- O LiteLLM do chart guarda as chaves dos provedores no banco dele, cifradas com a chave mestra. Trocar essa chave exige
  reiniciar o portal, para ele reenviar os modelos.
- O LiteLLM roda como root no container, porque a imagem dele é assim; sem capacidades e sem escalada.
