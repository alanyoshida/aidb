# 0039 — O gateway de saída busca a credencial no portal, com chave própria por sistema

* Status: aceito; estendido ao driver Kubernetes pelo [ADR 0040](0040-gateway-de-saida-no-kubernetes.md)
* Data: 2026-12-31
* Decidida em: change `gateway-credencial-sob-demanda`
* Relacionada: altera em parte o [ADR 0037](0037-gateway-de-saida-para-segredos-externos.md) (como a
  credencial chega ao sidecar, quando a revogação vale e como o registro das chamadas é autenticado)

## Contexto

No ADR 0037 o sidecar `<slug>-apigw` recebia rotas e credenciais prontas no ambiente. Trocar uma chave
recriava o sidecar, o que no Kubernetes recriaria o Pod, e uma credencial temporária, renovada a cada
hora por exemplo, faria isso a cada renovação. As apps precisam das mesmas APIs também no Kubernetes, e
a credencial poderá vir de outras origens além do catálogo do portal.

## Decisão

**O gateway pede ao portal a configuração e a credencial quando a app chama, e as guarda só na
memória.** Antes de atender, confere a configuração se a última conferência tem mais de 5 segundos. Com
o portal inalcançável ou com erro, segue com o que tem por até 15 minutos; recusado, descarta tudo na
hora.

**Cada gateway tem uma chave do próprio sistema**, derivada da chave mestra, do sistema e de uma versão
que sobe a cada criação do sidecar. **Ela nunca trafega:** pedido e resposta são selados com ela
(Fernet), porque o caminho até o portal é HTTP e o gateway divide a rede com a app. Um pedido selado
vale 60 segundos. O portal só entrega o que é do sistema da chave e aceita chaves derivadas das chaves
mestras anteriores.

**O token de serviço único deixa de ser necessário.** Ele fica aceito só para os sidecars antigos
registrarem chamadas até a reconciliação trocá-los.

Vale para o driver Docker. O Kubernetes ainda não oferece o gateway.

## Alternativas consideradas

- **External Secrets Operator:** o portal não veria o valor vindo de um cofre externo, mas só funciona no
  Kubernetes, é mais uma peça a operar, e uma credencial curta dependeria de duas sincronizações.
- **Arquivo montado de um Secret, relido pelo gateway:** mais simples para chave fixa, mas não atende bem
  credencial temporária e atrasa a revogação.
- **Enviar um token do sistema no cabeçalho:** quem lesse o tráfego HTTP teria o token e a credencial.
- **TLS entre o sidecar e o portal:** exigiria distribuir certificados.

## Consequências

- O portal entra no caminho das chamadas, com a tolerância de 15 minutos.
- Revogação, troca de valor e limite valem em até 5 segundos sem recriar o sidecar, e as chamadas em
  andamento terminam. Quando sai a última API ativa do sistema, o sidecar é removido.
- Os relógios do portal e do host dos gateways precisam concordar em até 60 segundos.
- A chave do sistema fica no ambiente do sidecar: quem controla o Docker do host a lê.
- Na atualização, portal e imagem base vão juntos, e a reconciliação troca os sidecars antigos. Mudar a
  imagem base configurada também troca o sidecar, porque ele e o portal falam um formato próprio.
- A imagem é obtida antes de invalidar a chave. Sem ela, o sidecar em execução continua. A exceção é o
  antigo, que não consulta o portal: se alguém pedir uma mudança (revogação, por exemplo), ele é removido
  antes de a imagem ser procurada, e as APIs do sistema param até o novo ser criado.
