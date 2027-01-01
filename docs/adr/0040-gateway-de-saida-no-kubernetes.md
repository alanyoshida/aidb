# 0040 — Gateway de saída no Kubernetes, com destinos internos declarados por quem instala

* Status: aceito
* Data: 2027-01-01
* Decidida em: change `gateway-no-kubernetes`
* Relacionada: estende ao driver Kubernetes o [ADR 0037](0037-gateway-de-saida-para-segredos-externos.md)
  e o [ADR 0039](0039-gateway-busca-a-credencial-no-portal.md), e abre uma exceção à recusa de `http` e de
  rede privada do 0037

## Contexto

O gateway de saída só existia no driver Docker; no Kubernetes o portal recusava ligar uma API externa. Com
o ADR 0039, o gateway busca rotas e credenciais no portal, e o contrato entre os dois não depende do driver.

Um serviço do próprio cluster, como um LiteLLM, também não podia ser destino: fica em rede privada e, muitas
vezes, em `http`. A opção que aceita destinos privados vale para qualquer endereço e não cobre `http`.

## Decisão

**O gateway é um container do Pod do sistema, só quando há API ativa.** Divide a rede com a app e escuta em
loopback, como no Docker. A chave dele gira a cada criação do Pod e fica no Secret do sistema, entregue só a
esse container.

**Ligar ou desligar uma API recria o Pod; o resto não.** Trocar valor, destino ou limite, revogar e excluir só
reaplicam a política de rede. Um gateway que sobrou sem API ativa fica no Pod, recusando tudo, até a próxima
recriação.

**Destino interno é declarado por quem instala**, um a um, por esquema, host e porta exatos
(`APPAIFORGE_API_GATEWAY_INTERNAL_DESTINATIONS`; no chart, `apiGateway.internalDestinations`). Só ele pode ser
`http` ou ficar em rede privada sem a opção global. Vale nos dois drivers. Uma lista inválida impede o portal
de subir. Loopback, link-local e metadados de nuvem são recusados sempre, pelo IP resolvido.

**A política de rede libera só os Pods ou as faixas declarados**, numa regra própria. Sem eles, o destino cai
na regra geral de saída, sujeita às faixas negadas da instalação.

## Alternativas consideradas

- **Marcar o destino interno na tela:** um admin da tela abriria a rede interna às apps.
- **Ignorar o item inválido da lista:** deixaria uma API fora do ar sem explicação.
- **Recriar o Pod para tirar o gateway que sobrou:** reiniciaria o agente para remover um container que já
  recusa tudo.

## Consequências

- Ligar ou desligar uma API reinicia o agente e a app do sistema, como no Docker. Mudar a CA adicional, a opção de
  destinos privados ou o endereço interno do portal também recria, no Kubernetes, os Pods com API ativa.
- A política vale para o Pod inteiro: a app alcança o destino interno direto, sem a credencial. Um destino que
  aceite chamadas sem autenticação fica aberto a ela.
- Em `http`, a credencial atravessa a rede em claro. É escolha de quem instala.
- Se o container do gateway cair, o Pod sai do Service até o kubelet religá-lo, como já acontece com os outros
  auxiliares.
- Tirar um destino da lista não corta o acesso de uma API ainda ativa. O gateway passa a recusar os destinos `http` e
  os `https` de rede privada sem a opção global. Um `https` público, ou privado com a opção ligada, volta a ser
  destino comum e continua recebendo a credencial. A porta de todo destino `https` segue liberada na regra geral. Para
  cortar, a API precisa ser desativada, revogada ou excluída.
- Nenhuma permissão nova no cluster.
