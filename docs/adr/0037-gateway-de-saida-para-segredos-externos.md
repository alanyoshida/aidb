# 0037 — Gateway de saída para segredos externos: a credencial fica no sidecar, nunca no container

* Status: aceito; alterado em parte pelo [ADR 0039](0039-gateway-busca-a-credencial-no-portal.md)
  (entrega da credencial, revogação e registro das chamadas) e pelo
  [ADR 0040](0040-gateway-de-saida-no-kubernetes.md) (gateway no Kubernetes e destinos internos declarados)
* Data: 2026-12-01
* Decidida em: change `gateway-de-segredos-externos`
* Relacionada: [ADR 0020](0020-broker-de-inferencia-com-litellm.md) (credencial de LLM fora do
  container); [ADR 0021](0021-gate-de-sql-no-data-plane-via-sidecar-proxy.md) (sidecar com a
  credencial do banco); [ADR 0022](0022-confinamento-de-rede-por-porta-tcp-via-landlock.md)
  (confinamento do agente por porta); [ADR 0024](0024-proxy-http-s-de-saida-obrigatorio-por-sistema.md)
  (proxy de saída); [ADR 0036](0036-catalogo-de-conexoes-autorizacao-e-ativacao.md) (catálogo com
  autorização por sistema)

## Contexto

Uma app gerada precisava chamar APIs externas autenticadas (inferência de LLM, por exemplo) e não
havia lugar para a chave: escrita no código ou no ambiente do container, ela ficaria ao alcance do
agente, que escreve esse código e roda no mesmo container (o supervisor inicia a app com o ambiente
inteiro do container). O proxy de saída não resolve: ele só faz túnel `CONNECT`, sem ver o conteúdo,
então não acrescenta cabeçalho.

## Decisão

**A credencial fica num sidecar por sistema (`<slug>-apigw`), nunca no container do sistema.** A app
recebe `EXTERNAL_API_<ALIAS>` com um endereço de loopback; o gateway acrescenta o cabeçalho de
autenticação e repassa ao destino cadastrado por HTTPS. É o mesmo padrão do gate de banco e do
broker: o valor só existe fora do container do sistema.

**Catálogo central, só admin, com autorização por sistema e ativação pelo dono.** Mesmo modelo das
conexões de banco (ADR 0036): o admin cadastra e autoriza com um limite de chamadas por minuto; o
dono ativa com um alias. Revogação, troca de valor e mudança de limite recriam só o sidecar.

**Só a app alcança o gateway.** A porta do gateway fica fora das portas liberadas ao agente pelo
Landlock (ADR 0022); por isso a ativação exige o sistema em `sandboxed` (ou só implantação). O driver
Kubernetes ainda não oferece o gateway e recusa a ativação.

**O segredo é preso ao destino.** O gateway monta a URL a partir do destino cadastrado, recusa
caminhos que tentam sair dele, não segue redirecionamentos, verifica o TLS e confere o IP resolvido a
cada chamada (nada de loopback, rede privada ou metadados de nuvem, salvo configuração explícita).
Se o destino ecoar a credencial, o cabeçalho é descartado ou a resposta é interrompida.

**Registro por chamada, sem conteúdo.** Método, caminho sem query, status, tamanhos e duração vão ao
portal em lote, por token de serviço, e aparecem na Auditoria do sistema.

## Consequências

- O agente não lê o valor, mas a app que ele escreve usa a chave à vontade e pode repassar as
  respostas, já que a rede da app não é confinada. Os controles sobre o uso são o destino preso, o
  limite por minuto, o registro e a revogação imediata.
- Só autenticação por cabeçalho fixo nesta versão (sem assinatura AWS, OAuth ou mTLS).
- Mais um container por sistema, só quando há API externa ativa.
- Nos sistemas com API externa ativa, `NO_PROXY` passa a cobrir o loopback, para clientes HTTP comuns
  da app não mandarem a chamada ao gateway pelo proxy de saída.
